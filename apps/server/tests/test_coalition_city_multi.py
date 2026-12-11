"""Actual multi-provider PvP rollback/retry and private owned effects.

Source/initial forces/contact/provider positions/dispatch sight/clock are explicit
fixtures. Native combat, losses, receipts and physical aftermath are real.
"""
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import UUID
from threading import Barrier

import pytest
from sqlalchemy import func, select

from app.cities.models import City
from app.combat.models import Battle
from app.combat.service import replay
from app.database import sessions
from app.diplomacy import coalition_city_combat as service
from app.diplomacy.coalition_city_models import CoalitionCityBattle, CoalitionCityPair, CoalitionCityParticipant
from app.diplomacy.coalition_city_records import decoded
from app.diplomacy.reinforcement_models import ReinforcementStation
from app.exploration.missions import Mission
from app.military.models import UnitLedger, UnitStack
from app.worlds.models import WorldClock
from app.worker import process_world
from tests.test_city import player
from tests.test_city_attack_progression import new_worker_at
from tests.test_coalition_city_records import incoming
from tests.test_interception_paid_air import finish
from tests.test_market_api import view as market_view
from tests.test_relations_api import act, discover


@pytest.mark.parametrize('deny_guest', [False, True], ids=['all-admitted', 'one-non-aggression'])
def test_three_support_armies_two_providers_rollback_and_concurrent_retry_keep_owned_effects_private(deny_guest):
    with player(admin=True) as operator, player() as attacker, player() as host, player() as provider, player() as guest:
        wid, attack_id, _, cut, _ = incoming(operator, attacker, host, provider,
            strong_attacker=True, extra_provider=guest, extra_army=True)
        guest_city = UUID(market_view(guest, wid)['city_id'])
        if deny_guest:
            with sessions() as db:
                attacker_city = db.get(Mission, attack_id).city_id
            discover(wid, attacker, guest_city)
            proposed = act(attacker, wid, guest_city, 'propose', 1, relation='non_aggression')
            assert proposed.status_code == 200, proposed.text
            proposal = proposed.json()['result']['relation']['proposal']['id']
            accepted = act(guest, wid, attacker_city, 'accept', 2, proposal_id=proposal)
            assert accepted.status_code == 200, accepted.text
        with sessions() as db:
            supports = list(db.scalars(select(Mission).where(Mission.world_id == wid, Mission.kind == 'reinforce')))
            assert len(supports) == 3 and len({m.city_id for m in supports}) == 2
            mids = [m.id for m in supports]
            populations = dict(db.execute(select(City.id, City.population).where(City.world_id == wid)).all())
            units = list(db.execute(select(UnitStack.army_id, UnitStack.unit, UnitStack.count, UnitStack.wound_milli)
                .where(UnitStack.world_id == wid).order_by(UnitStack.army_id, UnitStack.unit)).all())
        original = service.record
        def fail_after_owned_reports(*args, **kwargs):
            original(*args, **kwargs)
            raise RuntimeError('after-multi-owner-records')
        with sessions.begin() as db:
            db.get(WorldClock, wid).game_us = cut
        with patch.object(service, 'record', side_effect=fail_after_owned_reports):
            with pytest.raises(RuntimeError, match='after-multi-owner-records'):
                process_world(wid)
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id == wid)) == 0
            assert db.scalar(select(func.count()).select_from(CoalitionCityBattle).where(CoalitionCityBattle.world_id == wid)) == 0
            assert dict(db.execute(select(City.id, City.population).where(City.world_id == wid)).all()) == populations
            assert list(db.execute(select(UnitStack.army_id, UnitStack.unit, UnitStack.count, UnitStack.wound_milli)
                .where(UnitStack.world_id == wid).order_by(UnitStack.army_id, UnitStack.unit)).all()) == units
            assert all(db.get(ReinforcementStation, (wid, mid)).closed_us is None for mid in mids)
        gate = Barrier(2)
        def retry(_):
            gate.wait(timeout=10)
            return process_world(wid)
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(retry, [0, 1]))
        new_worker_at(wid, cut)
        with sessions() as db:
            reports = list(db.scalars(select(Battle).where(Battle.world_id == wid)))
            assert len(reports) == (4 if deny_guest else 5)
            assert db.scalar(select(func.count()).select_from(CoalitionCityBattle).where(CoalitionCityBattle.world_id == wid)) == 1
            assert db.scalar(select(func.count()).select_from(CoalitionCityParticipant).where(CoalitionCityParticipant.world_id == wid)) == len(reports)
            assert db.scalar(select(func.count()).select_from(CoalitionCityPair).where(CoalitionCityPair.world_id == wid)) == len(reports)-1
            view = decoded(db, reports[0])
            assert len(view.snapshot.defenders) == len(reports)-1 and len(view.result.defenders) == len(reports)-1
            assert len({f.side.faction for f in view.snapshot.defenders}) == (1 if deny_guest else 2)
            assert all(replay(db, report).matches for report in reports)
            for cid, population in populations.items():
                losses = sum(report.effects['population_lost'] for report in reports if report.city_id == cid)
                assert db.get(City, cid).population == population-losses
            for mid in mids:
                mission = db.get(Mission, mid)
                blocked = deny_guest and mission.city_id == guest_city
                assert mission.status == ('returning' if blocked else 'completed')
                assert mission.recall_requested_us is None
                assert db.get(ReinforcementStation, (wid, mid)).outcome == ('blocked' if blocked else 'lost')
                if blocked:
                    assert db.get(UnitStack, (wid, mission.army_id, 'frost_riflemen')).count == 5
            hashes = {r.id:r.result_hash for r in reports}
            ledger_count = db.scalar(select(func.count()).select_from(UnitLedger).where(
                UnitLedger.world_id == wid, UnitLedger.reason == 'battle_casualties'))
        new_worker_at(wid, cut)
        with sessions() as db:
            assert {r.id:r.result_hash for r in db.scalars(select(Battle).where(Battle.world_id == wid))} == hashes
            assert db.scalar(select(func.count()).select_from(UnitLedger).where(UnitLedger.world_id == wid,
                UnitLedger.reason == 'battle_casualties')) == ledger_count
        for client, expected in [(attacker, 1), (host, 1), (provider, 2), (guest, 0 if deny_guest else 1)]:
            owned = client.get(f'/api/v1/worlds/{wid}/reports')
            assert owned.status_code == 200 and len(owned.json()) == expected
            ids = {row['id'] for row in owned.json()}
            for report in reports:
                response = client.get(f'/api/v1/worlds/{wid}/reports/{report.id}')
                assert response.status_code == (200 if str(report.id) in ids else 404)
                if response.status_code == 200:
                    payload = response.json()
                    assert payload['formation_kinds'][str(report.army_id)] == report.snapshot['army_kind']
                    assert set(payload['formation_kinds']) == set(payload['formation_names'])
        finish(wid, attack_id)
        for mid in mids:
            finish(wid, mid)
