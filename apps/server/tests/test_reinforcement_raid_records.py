"""Actual NPC departure + native-frame report storage, under rolled-back FX.

Initial camp position/force/warning and player force/contact/clock are explicit
fixtures. This is not a normal grace/paid native v2 fight or public UI gate.
"""
from dataclasses import replace
from uuid import UUID, uuid4, uuid5

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.cities.models import City, Plot
from app.combat.coalition import ALGORITHM, Formation, simulate
from app.combat.coalition_effects import apply_formation_effects
from app.combat.coalition_snapshot import CoalitionSnapshot, replay
from app.combat.engine import Environment, Side, Stack
from app.combat.models import Battle, BattleRound
from app.combat.service import defense_stacks, effective_catalog, summary
from app.database import database, sessions
from app.main import app
from app.diplomacy import reinforcement_raid_records as service
from app.diplomacy.reinforcement_defense import prepare_defenders
from app.diplomacy.reinforcement_raid_models import ReinforcementRaidBattle, ReinforcementRaidParticipant, ReinforcementRaidRound
from app.economy.persistence import load_state
from app.exploration.geography import tile
from app.exploration.models import CityPosition
from app.military.persistence import garrison
from app.military.models import UnitStack
from app.npc.models import Camp
from app.npc.raids import Raid
from app.npc.service import stacks_adapter
from app.weather.engine import weather_at
from app.worlds.models import World
from tests.test_city import command, player
from tests.test_city_attacks import at
from tests.test_commanders_api import acquire, listing
from tests.test_interception_paid_air import finish
from tests.test_reinforcement_defense import drain
from tests.test_reinforcement_runtime import launched
from tests.test_reinforcement_dispatch import scenario
from tests.test_reinforcement_runtime import send


def departed(operator, host, provider, *, commanded=False, camp_count=2, camp_unit='frost_riflemen', extra_army=False):
    if commanded or extra_army:
        wid, cid, actor, body = scenario(operator, host, provider, maximum_orders=2 if extra_army else 1)
        if commanded:
            candidate = min(listing(provider, wid)['candidates'], key=lambda c: c['credits_milli'])
            hired = acquire(provider, wid, candidate['id'])
            assert hired.status_code == 200, hired.text
            assigned = command(provider, f'/{wid}/commanders/change', {'commander_id': candidate['id'],
                'action': 'assign', 'role': 'army', 'target_id': str(body.army_id)})
            assert assigned.status_code == 200, assigned.text
        mid = UUID(send(wid, actor, body, uuid4()).result['mission_id'])
        if extra_army:
            from tests.test_reinforcement_economy import add_force
            second = add_force(wid, cid, provider)
            send(wid, actor, body.model_copy(update={'army_id': second}), uuid4())
        with sessions() as db:
            from app.exploration.mission_queue import decode
            from app.exploration.missions import Mission
            mission = db.get(Mission, mid)
            plan = decode(mission)
            arrival = mission.started_us+sum(plan.durations_us[:plan.turn_index])
    else:
        wid, _, actor, body, _, _, mid, _, arrival = launched(operator, host, provider)
    rid, boundary = depart_raid(wid, body.recipient_city_id, arrival, camp_count=camp_count, camp_unit=camp_unit)
    return wid, actor, body, mid, rid, boundary


def depart_raid(wid, recipient_id, arrival, *, camp_count=2, camp_unit='frost_riflemen'):
    at(wid, arrival)
    departure = arrival+123000000
    with sessions.begin() as db:
        db.scalar(select(World).where(World.id == wid).with_for_update())
        recipient = db.get(City, recipient_id)
        position = db.get(CityPosition, (wid, recipient.id))
        camp = db.scalar(select(Camp).where(Camp.world_id == wid, Camp.kind == 'raider_camp'))
        occupied = {(p.x, p.y) for p in db.scalars(select(Camp).where(Camp.world_id == wid, Camp.id != camp.id))}
        occupied |= {(p.x, p.y) for p in db.scalars(select(CityPosition).where(CityPosition.world_id == wid))}
        point = next((x, y) for x, y in [(position.x+1, position.y), (position.x-1, position.y),
            (position.x, position.y+1), (position.x, position.y-1)] if 0 <= x <= 255 and 0 <= y <= 255 and (x, y) not in occupied)
        # Explicit initial camp/warning boundary. Real depart then spends half
        # the camp army and calculates actual physical travel and provisions.
        camp.x, camp.y, camp.phase, camp.stage = *point, 'active', 2
        camp.units = stacks_adapter.dump_python((Stack('npc:'+camp_unit, camp_unit, camp_count),), mode='json')
        camp.next_us = departure+36000000000
        raid = db.scalar(select(Raid).where(Raid.world_id == wid, Raid.city_id == recipient.id))
        raid.phase, raid.changed_us, raid.due_us = 'warning', arrival, departure
        raid.camp_id, raid.generation, raid.origin = camp.id, camp.generation, {'x': camp.x, 'y': camp.y}
        rid, camp_id = raid.id, camp.id
    at(wid, departure)
    with sessions() as db:
        raid = db.get(Raid, rid)
        assert raid.phase == 'outbound' and raid.plan_hash and raid.due_us > departure
        assert sum(s['count'] for s in raid.units) == camp_count//2
        assert sum(s['count'] for s in db.get(Camp, camp_id).units) == camp_count-camp_count//2
        boundary = raid.due_us
    return rid, boundary


def frame(db, wid, body, rid, boundary):
    world, catalog, recipient = drain(db, wid, body.recipient_city_id, boundary)
    raid = db.get(Raid, rid)
    # Enter the real arrival boundary for isolated recording-component checks,
    # without the full callback/aftermath. All FX/history/time roll back together.
    raid.changed_us = boundary
    contexts = prepare_defenders(db, world, recipient, catalog, boundary)
    host_army = garrison(db, recipient)
    state = load_state(db, world, recipient, catalog)
    plots = list(db.scalars(select(Plot).where(Plot.world_id == wid, Plot.city_id == recipient.id)))
    military = effective_catalog(catalog.military, state)
    own = Formation(host_army.id, recipient.id, recipient.account_id,
        Side(defense_stacks(plots, military), morale=state.morale, supply_permille=state.plan.military_supply_permille,
            faction=catalog.faction_profile(state.faction).combat()))
    npc = Formation(uuid5(rid, 'npc-force'), uuid5(rid, 'npc-origin'), uuid5(rid, 'npc-controller'),
        Side(stacks_adapter.validate_python(raid.units)))
    position = db.get(CityPosition, (wid, recipient.id))
    environment = Environment(tile(world.seed, (position.x, position.y)).terrain,
        weather_at(world.seed, recipient.region, boundary).temperature)
    snapshot = CoalitionSnapshot(2, ALGORITHM, world.catalog_id, military, service.seed_for(world, raid), environment,
        (npc,), (own, *(c.formation for c in contexts)), host_army.id)
    result = simulate(military, snapshot.attackers, snapshot.defenders, environment, snapshot.seed)
    effects = {host_army.id: apply_formation_effects(db, world, recipient, host_army.id,
        service.battle_id(rid, host_army.id), snapshot, result, boundary, plots, reward_source='npc_raid')}
    for context in contexts:
        effects[context.army.id] = apply_formation_effects(db, world, context.city, context.army.id,
            service.battle_id(rid, context.army.id), replace(snapshot, source_army_id=context.army.id), result,
            boundary, [], reward_source='npc_raid')
    return world, raid, snapshot, result, effects


def cleanup(provider, wid, mid):
    # The component transaction was rolled back. Recall before the actual raid
    # arrival so its real existing v1 NPC fight/return and player return can run.
    recalled = command(provider, f'/{wid}/missions/{mid}/recall', {})
    assert recalled.status_code == 200, recalled.text
    finish(wid, mid)


def test_actual_native_bindings_share_rounds_keep_private_effects_replay_and_identical_receipts():
    with player(admin=True) as operator, player() as host, player() as provider, player() as outsider:
        wid, actor, body, mid, rid, boundary = departed(operator, host, provider)
        outsider_city = command(outsider, f'/{wid}/join', {'city_name': 'Nonparticipant observer', 'faction': 'foundry'})
        assert outsider_city.status_code == 200, outsider_city.text
        with sessions() as db:
            world, raid, snapshot, result, effects = frame(db, wid, body, rid, boundary)
            reports = service.record(db, world, raid, snapshot, result, effects)
            host_actor = db.get(City, body.recipient_city_id).account_id
            stranger = db.get(City, UUID(outsider_city.json()['result']['city_id'])).account_id
            assert len(reports) == 2 and result.rounds
            assert db.scalar(select(func.count()).select_from(ReinforcementRaidBattle).where(
                ReinforcementRaidBattle.world_id == wid)) == 1
            assert db.scalar(select(func.count()).select_from(ReinforcementRaidRound).where(
                ReinforcementRaidRound.world_id == wid)) == len(result.rounds)
            assert db.scalar(select(func.count()).select_from(BattleRound).where(BattleRound.world_id == wid)) == 0
            for report in reports:
                restored = service.read_owned(db, world, report.account_id, report.id)
                assert restored.result == result and replay(restored.snapshot, restored.result)
                assert restored.battle.effects == effects[report.army_id]
                assert summary(report, 0).rounds == len(result.rounds)
                other = actor if report.account_id == host_actor else host_actor
                for forbidden in (other, stranger):
                    with pytest.raises(HTTPException) as denied:
                        service.read_owned(db, world, forbidden, report.id)
                    assert denied.value.status_code == 404
            # Real HTTP handlers/authentication and native calculated records,
            # sharing only this rollback session, not mocked report responses.
            previous = app.dependency_overrides.get(database)
            app.dependency_overrides[database] = lambda: db
            try:
                for report in reports:
                    owner = host if report.account_id == host_actor else provider
                    other_client = provider if owner is host else host
                    path = f'/api/v1/worlds/{wid}/reports/{report.id}'
                    response = owner.get(path)
                    assert response.status_code == 200, response.text
                    payload = response.json()
                    assert payload['version'] == 2 and payload['army_id'] == str(report.army_id)
                    assert payload['seed'] == str(snapshot.seed)
                    assert payload['formation_names'][str(report.army_id)] == report.snapshot['army_name']
                    assert payload['formation_kinds'][str(report.army_id)] == report.snapshot['army_kind']
                    assert set(payload['formation_kinds']) == set(payload['formation_names'])
                    assert payload['effects']['damage_dealt_milli'] == effects[report.army_id]['damage_dealt_milli']
                    assert payload['effects']['population_after'] == effects[report.army_id]['population_after']
                    assert len(payload['round_details']) == len(result.rounds)
                    assert 'effects' not in payload['defenders'][0]
                    checked = owner.get(path+'/replay')
                    assert checked.status_code == 200, checked.text
                    assert checked.json()['matches'] is True
                    assert checked.json()['replay_hash'] == report.result_hash
                    for denied_client in (other_client, outsider):
                        for suffix in ('', '/replay'):
                            denied_response = denied_client.get(path+suffix)
                            assert denied_response.status_code == 404, denied_response.text
                            assert denied_response.json()['detail'] == 'battle_not_found'
                    listed = owner.get(f'/api/v1/worlds/{wid}/reports')
                    assert listed.status_code == 200
                    assert {row['id'] for row in listed.json()} == {str(report.id)}
                    assert listed.json()[0]['rounds'] == len(result.rounds)
            finally:
                if previous is None:
                    del app.dependency_overrides[database]
                else:
                    app.dependency_overrides[database] = previous
            assert [r.id for r in service.record(db, world, raid, snapshot, result, effects)] == [r.id for r in reports]
            with pytest.raises(RuntimeError, match='receipt conflict'):
                service.record(db, world, raid, snapshot, result, {**effects, reports[0].army_id: {}})
            db.rollback()
        cleanup(provider, wid, mid)


def test_native_history_cannot_be_changed_deleted_or_rebound_to_another_owned_army():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, _, body, mid, rid, boundary = departed(operator, host, provider)
        with sessions() as db:
            world, raid, snapshot, result, effects = frame(db, wid, body, rid, boundary)
            reports = service.record(db, world, raid, snapshot, result, effects)
            for table, field in [('reinforcement_raid_battles', 'world_revision=world_revision+1'),
                    ('reinforcement_raid_rounds', 'sequence=sequence'),
                    ('reinforcement_raid_participants', 'army_id=army_id')]:
                for statement in [f'UPDATE {table} SET {field}', f'DELETE FROM {table}']:
                    with pytest.raises(DBAPIError, match='is immutable'):
                        with db.begin_nested():
                            db.execute(text(statement+' WHERE world_id=:world'), {'world': wid})
            provider_report = next(r for r in reports if r.account_id != raid.account_id)
            with pytest.raises(DBAPIError, match='host report is not its garrison'):
                with db.begin_nested():
                    # A new report row cannot masquerade as the host garrison.
                    fake = Battle(id=uuid4(), world_id=wid, army_id=provider_report.army_id,
                        city_id=provider_report.city_id, account_id=provider_report.account_id,
                        catalog_id=provider_report.catalog_id, kind='raid', game_us=boundary,
                        request_hash=provider_report.request_hash, snapshot=provider_report.snapshot,
                        snapshot_hash=provider_report.snapshot_hash, result=provider_report.result,
                        result_hash=provider_report.result_hash, effects=provider_report.effects)
                    db.add(fake)
                    db.flush()
                    db.add(ReinforcementRaidParticipant(world_id=wid, battle_id=fake.id, raid_id=rid,
                        army_id=fake.army_id, city_id=fake.city_id, account_id=fake.account_id,
                        mission_id=None, role='garrison'))
                    db.flush()
            with pytest.raises(DBAPIError, match='actual outbound owned arrival'):
                with db.begin_nested():
                    db.execute(text("""INSERT INTO reinforcement_raid_battles
                        SELECT world_id,raid_id,catalog_id,army_id,city_id,account_id,settled_us,world_revision,phase_count,
                        jsonb_set(snapshot,'{attackers,0,side,stacks,0,count}','2'::jsonb),snapshot_hash,result,result_hash
                        FROM reinforcement_raid_battles WHERE world_id=:world"""), {'world': wid})
            db.rollback()
        cleanup(provider, wid, mid)


def test_native_recording_rejects_wrong_result_or_missing_effects_before_history_write():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, _, body, mid, rid, boundary = departed(operator, host, provider)
        with sessions() as db:
            world, raid, snapshot, result, effects = frame(db, wid, body, rid, boundary)
            with pytest.raises(RuntimeError, match='deterministic native calculation'):
                service.record(db, world, raid, snapshot, replace(result, winner='draw'), effects)
            with pytest.raises(RuntimeError, match='all owned effects'):
                service.record(db, world, raid, snapshot, result, {})
            other = next(t for t in snapshot.military.combat.terrains if t != snapshot.environment.terrain)
            wrong_snapshot = replace(snapshot, environment=replace(snapshot.environment, terrain=other))
            wrong_result = simulate(wrong_snapshot.military, wrong_snapshot.attackers, wrong_snapshot.defenders,
                wrong_snapshot.environment, wrong_snapshot.seed)
            with pytest.raises(RuntimeError, match='actual target environment'):
                service.record(db, world, raid, wrong_snapshot, wrong_result, effects)
            assert db.get(ReinforcementRaidBattle, (wid, rid)) is None
            db.rollback()
        cleanup(provider, wid, mid)


def test_recorder_checks_own_contribution_and_real_paid_commander_reward_before_binding():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, _, body, mid, rid, boundary = departed(operator, host, provider, commanded=True)
        with sessions() as db:
            world, raid, snapshot, result, effects = frame(db, wid, body, rid, boundary)
            host_effect = effects[snapshot.source_army_id]
            assert effects[body.army_id]['commander']['experience_gained'] > 0
            with pytest.raises(RuntimeError, match='owned effects disagree'):
                service.record(db, world, raid, snapshot, result, {**effects, body.army_id: host_effect})
            assert db.get(ReinforcementRaidBattle, (wid, rid)) is None
            stripped = {k: v for k, v in effects[body.army_id].items() if k != 'commander'}
            with pytest.raises(RuntimeError, match='owned reward evidence'):
                service.record(db, world, raid, snapshot, result, {**effects, body.army_id: stripped})
            outcome = next(f for f in result.defenders if f.initial.army_id == body.army_id)
            survivor = outcome.survivors[0]
            row = db.get(UnitStack, (wid, body.army_id, survivor.unit))
            assert row.wound_milli > 0
            row.wound_milli = 0
            with pytest.raises(RuntimeError, match='unit effects have not been applied'):
                service.record(db, world, raid, snapshot, result, effects)
            row.wound_milli = survivor.wound_milli
            reports = service.record(db, world, raid, snapshot, result, effects)
            own = next(r for r in reports if r.army_id == body.army_id)
            assert service.decoded(db, own).battle.effects['commander'] == effects[body.army_id]['commander']
            # JSON dictionary corruption in memory cannot silently pass private
            # restore, independently of native immutable UPDATE/DELETE guards.
            original = own.effects['population_after']
            own.effects['population_after'] = original+1
            with pytest.raises(RuntimeError, match='integrity failure'):
                service.decoded(db, own)
            own.effects['population_after'] = original
            row = db.get(ReinforcementRaidRound, (wid, rid, 0))
            original = row.payload['number']
            row.payload['number'] = original+1
            with pytest.raises(RuntimeError, match='integrity failure'):
                service.decoded(db, own)
            row.payload['number'] = original
            assert replay(service.decoded(db, own).snapshot, result)
            db.rollback()
        cleanup(provider, wid, mid)
