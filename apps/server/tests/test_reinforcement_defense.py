"""Native station preparation, owned supplies and actual coalition input.

Source/seed46/initial force/contact/paused monotonic clock are explicit fixtures.
No native battle, casualties, commander reward or report result is mocked.
"""
from uuid import UUID, uuid4, uuid5

import pytest
from sqlalchemy import func, select

from app.cities.models import City
from app.combat.coalition import Formation, simulate
from app.combat.engine import Environment, Side, Stack
from app.combat.models import Battle
from app.content import load_catalog
from app.database import sessions
from app.diplomacy.reinforcement_defense import prepare_defenders
from app.diplomacy.reinforcement_economy import settle_providers
from app.diplomacy.reinforcement_models import ReinforcementStation
from app.economy.engine import FACTOR
from app.economy.kernel import settle_economy_timeline
from app.economy.persistence import load_state
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import save_stock, stock_state
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.military.models import Army, UnitLedger, UnitStack
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_commanders_api import acquire, listing
from tests.test_city_attacks import at
from tests.test_interception_paid_air import finish
from tests.test_reinforcement_dispatch import scenario
from tests.test_reinforcement_economy import add_force
from tests.test_reinforcement_permissions import change
from tests.test_reinforcement_runtime import launched, send


def drain(db, wid, recipient_id, cut):
    world = db.scalar(select(World).where(World.id == wid).with_for_update())
    catalog, recipient = world_catalog(db, world), db.get(City, recipient_id)
    db.get(WorldClock, wid).game_us = cut
    state, _ = settle_economy_timeline(db, world, recipient, catalog, cut)
    assert state.time_us == cut
    assert not settle_providers(db, world, catalog, recipient, cut)
    return world, catalog, recipient


@pytest.mark.parametrize('recipient_faction', ['foundry', 'black_oil'])
def test_actual_owned_formation_uses_elapsed_stock_and_live_provider_modifiers_without_postponing_wait(recipient_faction):
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, cid, actor, body, _, _, mid, plan, arrival = launched(operator, host, provider,
            recipient_faction=recipient_faction)
        at(wid, arrival)
        cut = arrival+123000000
        with sessions.begin() as db:
            world, catalog, recipient = drain(db, wid, body.recipient_city_id, cut)
            m = db.get(Mission, mid)
            before, due = dict(m.supplies), m.due_us
            rate = stock_state(m, plan).food_rate
            station = db.get(ReinforcementStation, (wid, mid))
            window = (station.arrived_us, station.expires_us)
            revision = db.get(WorldClock, wid).revision
            context, = prepare_defenders(db, world, recipient, catalog, cut)
            assert context.mission.id == mid and context.city.id == cid and context.army.id == body.army_id
            f = context.formation
            assert (f.army_id, f.city_id, f.account_id) == (body.army_id, cid, actor)
            provider_state = load_state(db, world, context.city, catalog)
            assert f.side.morale == provider_state.morale
            assert f.side.faction == catalog.faction_profile(provider_state.faction).combat()
            if recipient_faction == 'black_oil':
                host_state = load_state(db, world, recipient, catalog)
                assert f.side.faction != catalog.faction_profile(host_state.faction).combat()
            assert f.side.supply_permille == 1000 and f.side.commander_attack_permille == 1000
            assert m.supplies['food'] == before['food']-rate*123000000*FACTOR
            assert m.due_us == due and m.settled_us == cut and m.step == plan.turn_index
            assert m.return_plan == {} and m.recall_requested_us is None
            assert (station.arrived_us, station.expires_us) == window and station.closed_us is None
            assert prepare_defenders(db, world, recipient, catalog, cut)[0].formation == f
            assert m.supplies['food'] == before['food']-rate*123000000*FACTOR
            assert db.get(WorldClock, wid).revision == revision
            # Feed actual native inputs into the new resolver; this is a domain
            # calculation, not a persisted fight/effect or authorized NPC raid.
            npc = Formation(uuid5(mid, 'npc-army-fixture'), uuid5(mid, 'npc-city-fixture'),
                uuid5(mid, 'npc-owner-fixture'), Side((Stack('npc:rifle', 'frost_riflemen', 20),)))
            result = simulate(catalog.military, (npc,), (f,), Environment('frozen_plains', -20), 123)
            assert result.defenders[0].initial.army_id == body.army_id and result.rounds
            assert db.get(UnitStack, (wid, body.army_id, 'frost_riflemen')).count == 5
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id == wid)) == 0
        finish(wid, mid)


def test_provider_economy_must_be_drained_before_any_carried_stock_is_consumed():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, _, _, body, _, _, mid, _, arrival = launched(operator, host, provider)
        at(wid, arrival)
        with sessions() as db:
            world = db.get(World, wid)
            catalog, recipient = world_catalog(db, world), db.get(City, body.recipient_city_id)
            cut = arrival+123000000
            before = dict(db.get(Mission, mid).supplies)
            with pytest.raises(RuntimeError, match='host economy boundary'):
                prepare_defenders(db, world, recipient, catalog, cut)
            settle_economy_timeline(db, world, recipient, catalog, cut)
            with pytest.raises(RuntimeError, match='provider economy boundary'):
                prepare_defenders(db, world, recipient, catalog, cut)
            assert db.get(Mission, mid).supplies == before
            db.rollback()
        finish(wid, mid)


@pytest.mark.parametrize('mutation', ['plan', 'army_status', 'future_position_time'])
def test_native_frame_corruption_is_rejected_before_consuming_any_supplies(mutation):
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, _, _, body, _, _, mid, _, arrival = launched(operator, host, provider)
        at(wid, arrival)
        with sessions() as db:
            cut = arrival+123000000
            world, catalog, recipient = drain(db, wid, body.recipient_city_id, cut)
            mission = db.get(Mission, mid)
            before = dict(mission.supplies)
            if mutation == 'plan':
                mission.plan = {**mission.plan, 'cargo_milli': mission.plan['cargo_milli']+1}
            elif mutation == 'army_status':
                db.get(Army, mission.army_id).status = 'stationed'
            else:
                mission.settled_us = cut+1
            expected = 'plan integrity failure' if mutation == 'plan' else 'physical boundary'
            with pytest.raises(RuntimeError, match=expected):
                prepare_defenders(db, world, recipient, catalog, cut)
            assert mission.supplies == before
            db.rollback()
        finish(wid, mid)


def test_exclusive_expiry_does_not_create_a_defender_or_consume_carried_stock():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, _, _, body, _, _, mid, _, arrival = launched(operator, host, provider)
        at(wid, arrival)
        with sessions() as db:
            world, catalog, recipient = drain(db, wid, body.recipient_city_id, arrival+3600000000)
            # Exclusive expiry removes occupancy rather than creating a defender.
            before = dict(db.get(Mission, mid).supplies)
            assert prepare_defenders(db, world, recipient, catalog, arrival+3600000000) == ()
            assert db.get(Mission, mid).supplies == before
            db.rollback()
        finish(wid, mid)


def test_current_revoked_and_regranted_permission_never_reenters_defensive_inputs():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, cid, _, body, _, _, mid, _, arrival = launched(operator, host, provider)
        at(wid, arrival)
        cut = arrival+123000000
        with sessions.begin() as db:
            db.get(WorldClock, wid).game_us = cut
        change(wid, host, cid, False)
        change(wid, host, cid, True)
        at(wid, cut)
        with sessions.begin() as db:
            world, catalog, recipient = drain(db, wid, body.recipient_city_id, cut)
            assert prepare_defenders(db, world, recipient, catalog, cut) == ()
            assert db.get(ReinforcementStation, (wid, mid)).outcome == 'blocked'
            assert db.get(Mission, mid).status == 'returning'
        finish(wid, mid)


def test_due_rights_change_callback_must_run_before_a_defensive_snapshot():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, cid, _, body, _, _, mid, _, arrival = launched(operator, host, provider)
        at(wid, arrival)
        cut = arrival+123000000
        with sessions.begin() as db:
            db.get(WorldClock, wid).game_us = cut
        change(wid, host, cid, False)
        with sessions() as db:
            world, catalog, recipient = drain(db, wid, body.recipient_city_id, cut)
            mission = db.get(Mission, mid)
            before = dict(mission.supplies)
            assert mission.due_us == cut
            with pytest.raises(RuntimeError, match='physical boundary'):
                prepare_defenders(db, world, recipient, catalog, cut)
            assert mission.supplies == before
            db.rollback()
        at(wid, cut)
        finish(wid, mid)


def test_unsupplied_provider_keeps_own_penalty_instead_of_borrowing_host_food():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, _, _, body, _, _, mid, plan, arrival = launched(operator, host, provider)
        at(wid, arrival)
        with sessions.begin() as db:
            world, catalog, recipient = drain(db, wid, body.recipient_city_id, arrival+120000000)
            mission = db.get(Mission, mid)
            stock = stock_state(mission, plan)
            stock.abandoned['food'] = stock.abandoned.get('food', 0)+mission.supplies['food']
            mission.supplies = {**mission.supplies, 'food': 0}
            save_stock(mission, stock)
            context, = prepare_defenders(db, world, recipient, catalog, arrival+120000000)
            assert context.formation.side.supply_permille == 250
            assert context.formation.side.stacks[0].count == 5
            assert stock_state(mission, plan).hungry_us == 120000000
        finish(wid, mid)


def test_actual_hunger_attrition_can_remove_last_troop_before_snapshot_without_inventing_a_battle():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, _, _, body, _, _, mid, plan, arrival = launched(operator, host, provider, force=1)
        at(wid, arrival)
        with sessions.begin() as db:
            world, catalog, recipient = drain(db, wid, body.recipient_city_id, arrival+120000000)
            mission = db.get(Mission, mid)
            stock = stock_state(mission, plan)
            # Explicit shortage/history boundary; actual attrition decides loss.
            stock.abandoned['food'] = stock.abandoned.get('food', 0)+mission.supplies['food']
            mission.supplies = {**mission.supplies, 'food': 0}
            stock.hungry_us = 3600000000-60000000
            save_stock(mission, stock)
            assert prepare_defenders(db, world, recipient, catalog, arrival+120000000) == ()
            assert db.get(ReinforcementStation, (wid, mid)).outcome == 'lost'
            assert mission.status == 'completed' and db.get(Army, mission.army_id).status == 'stationed'
            assert prepare_defenders(db, world, recipient, catalog, arrival+120000000) == ()
            assert db.scalar(select(func.sum(UnitLedger.delta)).where(UnitLedger.world_id == wid,
                UnitLedger.correlation_id == mid, UnitLedger.delta < 0)) == -1
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id == wid)) == 0


def test_changed_recipient_position_returns_physically_instead_of_admitting_stale_station():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, _, _, body, _, _, mid, plan, arrival = launched(operator, host, provider)
        at(wid, arrival)
        with sessions.begin() as db:
            world, catalog, recipient = drain(db, wid, body.recipient_city_id, arrival+123000000)
            position = db.get(CityPosition, (wid, recipient.id))
            # Temporary position mismatch boundary, not a city relocation feature.
            original = (position.x, position.y)
            position.x = (position.x+1) % 256
            assert prepare_defenders(db, world, recipient, catalog, arrival+123000000) == ()
            mission = db.get(Mission, mid)
            assert db.get(ReinforcementStation, (wid, mid)).outcome == 'blocked'
            assert mission.status == 'returning' and decode(mission).points[-1] == plan.points[0]
            position.x, position.y = original
        finish(wid, mid)


def test_two_same_provider_missions_remain_separate_owned_formations_with_independent_supplies():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, cid, actor, body = scenario(operator, host, provider, maximum_orders=2)
        second = add_force(wid, cid, provider)
        option = min(listing(provider, wid)['candidates'], key=lambda c: c['credits_milli'])
        hired = acquire(provider, wid, option['id'])
        assert hired.status_code == 200, hired.text
        assigned = command(provider, f'/{wid}/commanders/change', {'commander_id': option['id'],
            'action': 'assign', 'role': 'army', 'target_id': str(body.army_id)})
        assert assigned.status_code == 200, assigned.text
        mids = [UUID(send(wid, actor, b, uuid4()).result['mission_id'])
            for b in (body, body.model_copy(update={'army_id': second}))]
        with sessions() as db:
            arrival = max(db.get(Mission, mid).started_us+sum(decode(db.get(Mission, mid)).durations_us[
                :decode(db.get(Mission, mid)).turn_index]) for mid in mids)
        at(wid, arrival)
        with sessions.begin() as db:
            world, catalog, recipient = drain(db, wid, body.recipient_city_id, arrival+123000000)
            before = {m: (dict(db.get(Mission, m).supplies), db.get(Mission, m).due_us,
                db.get(Mission, m).settled_us) for m in mids}
            forms = prepare_defenders(db, world, recipient, catalog, arrival+123000000)
            assert len(forms) == 2 and {f.formation.army_id for f in forms} == {body.army_id, second}
            assert {f.formation.account_id for f in forms} == {actor}
            for context in forms:
                m = context.mission
                rate = stock_state(m, decode(m)).food_rate
                assert m.supplies['food'] == before[m.id][0]['food']-rate*(arrival+123000000-before[m.id][2])*FACTOR
                assert m.due_us == before[m.id][1]
                assert (context.formation.side.commander_attack_permille > 1000) == (m.army_id == body.army_id)
            assert tuple(f.formation for f in prepare_defenders(db, world, recipient, catalog, arrival+123000000)) == tuple(
                f.formation for f in forms)
        for mid in mids:
            finish(wid, mid)


def test_inactive_and_cross_world_defense_are_rejected_without_database_access():
    world, catalog = World(id=uuid4()), load_catalog('city-combat-1')
    assert prepare_defenders(None, world, City(world_id=world.id), catalog, 0) == ()
    with pytest.raises(RuntimeError, match='Cross-world'):
        prepare_defenders(None, world, City(world_id=uuid4()), catalog, 0)
    with pytest.raises(ValueError, match='time'):
        prepare_defenders(None, None, None, None, True)
