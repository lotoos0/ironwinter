"""Real internal paid dispatch; explicit content/force/city-position fixtures.

No public action, patrol wake, encounter or physical return is claimed here.
Successful launches stay inside rollback-only test transactions.
"""
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select

from app.cities.models import Balance, City, Ledger
from app.database import sessions
from app.diplomacy.interception_dispatch import InterceptionCommand, dispatch
from app.diplomacy.interception_models import InterceptionOrder
from app.diplomacy.models import RelationEvent
from app.diplomacy.patrol_models import InterceptionPatrol
from app.diplomacy.protection import party
from app.diplomacy.relations import latest
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.economy.persistence import load_state
from app.exploration.mission_queue import decode
from app.exploration.mission_schemas import DispatchScout
from app.exploration.mission_service import quoted_plan
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.exploration.geography import region
from app.military.models import Army
from app.simulation.models import Outbox
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_city_attack_progression import owned_army
from tests.test_interception_patrol_quote import setup as quoted_setup
from tests.test_relations_api import act


def acquire_equipped(client, wid, city_id):
    """Real recruitment/equip commands with an explicit initial gear fixture."""
    from tests.test_commanders_api import acquire, listing
    from app.commanders.persistence import save_inventory
    bought = acquire(client, wid, listing(client, wid)['candidates'][0]['id'])
    assert bought.status_code == 200, bought.text
    identifier = bought.json()['result']['commander_id']
    with sessions.begin() as db:
        world, city = db.get(World, wid), db.get(City, city_id)
        rules = world_catalog(db, world).commanders
        item = next(iter(rules.equipment))
        save_inventory(db, city, rules, {item: 1}, reason='field_gear_fixture', correlation_id=uuid4(), game_us=0)
    equipped = command(client, f'/{wid}/commanders/change', {'commander_id': identifier, 'action': 'equip', 'item': item})
    assert equipped.status_code == 200, equipped.text
    return identifier


def setup(operator, attacker, defender, *, visible=True, enabled=True, active=16,
          target_count=1, target_commander=False, target_trade=False, trade_quantity=1000):
    wid, cid, did, aid = quoted_setup(operator, attacker, defender, enabled=enabled, active=active)
    for client in (attacker, defender):
        response = command(client, f'/{wid}/city/survival', {'setting': 1, 'automation': True, 'reserve_hours': 1,
            'priorities': ['heating', 'food', 'industry', 'civic', 'construction', 'extraction']})
        assert response.status_code == 200, response.text
    with sessions() as db:
        gid = db.scalar(select(Army.id).where(Army.world_id == wid, Army.city_id == did, Army.kind == 'garrison'))
        pos = db.get(CityPosition, (wid, cid))
        destination = (pos.x, pos.y)
    target_army = owned_army(defender, wid, gid, target_count, 'Visible target force')
    if target_commander:
        commander_id = acquire_equipped(defender, wid, did)
        assigned = command(defender, f'/{wid}/commanders/change', {'commander_id': commander_id,
            'action': 'assign', 'role': 'army', 'target_id': target_army})
        assert assigned.status_code == 200, assigned.text
    if target_trade:
        from app.market import persistence, shipments
        with sessions.begin() as db:
            world = db.scalar(select(World).where(World.id == wid).with_for_update())
            catalog = world_catalog(db, world)
            seller, buyer = db.get(City, did), db.get(City, cid)
            offer = persistence.create_offer(db, world, seller, catalog, uuid4(), 'steel', trade_quantity, 750, 0)
            order = persistence.reserve_order(db, world, buyer, catalog, offer, uuid4(), trade_quantity, 0)
            result = shipments.dispatch(db, world, seller.account_id, uuid4(),
                shipments.DispatchTrade(order_id=order.id, army_id=target_army))
            tid = UUID(result.result['mission_id'])
    else:
        sent = command(defender, f'/{wid}/missions/scout',
            {'army_id': target_army, 'x': destination[0], 'y': destination[1]})
        assert sent.status_code == 200, sent.text
        tid = UUID(sent.json()['result']['mission_id'])
    with sessions.begin() as db:
        target = db.get(Mission, tid)
        point = decode(target).points[target.step]
        city = db.get(City, cid)
        if visible:
            # Current native fog comes from the actual city radius, not patched
            # sight or old remembered contact. Geometry is a labelled fixture.
            pos = db.get(CityPosition, (wid, cid))
            pos.x, pos.y = point[0]+1, point[1]
            city.region = region((pos.x, pos.y))
        actor = city.account_id
    body = InterceptionCommand(army_id=aid, target_mission_id=tid, x=point[0], y=point[1],
        patrol_seconds=600, expected_pair_revision=3, confirm_losses=True)
    return wid, cid, did, actor, body


def snapshot(db, wid, cid, aid):
    return (dict(db.execute(select(Balance.resource, Balance.amount).where(Balance.world_id == wid,
                Balance.city_id == cid)).all()), db.get(Army, aid).status, db.get(WorldClock, wid).revision,
        tuple(db.scalar(select(func.count()).select_from(model).where(model.world_id == wid))
            for model in (Mission, InterceptionOrder, InterceptionPatrol, RelationEvent, Ledger, Outbox)))


@pytest.mark.parametrize('ambush', [False, True])
def test_real_dispatch_pays_complete_patrol_and_freezes_actual_target_without_disclosing_ambush(ambush):
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, cid, did, actor, body = setup(operator, attacker, defender)
        if ambush:
            body = body.model_copy(update={'y': body.y+1})
        with sessions() as db:
            world, city = db.get(World, wid), db.get(City, cid)
            catalog = world_catalog(db, world)
            before = snapshot(db, wid, cid, body.army_id)
            state = load_state(db, world, city, catalog)
            total_before = {r: state.total(r) for r in ('food', 'fuel')}
            target = db.get(Mission, body.target_mission_id)
            target_state = (target.step, target.due_us, dict(target.supplies), target.plan_hash)
            plan = quoted_plan(db, world, city, catalog,
                DispatchScout(army_id=body.army_id, x=body.x, y=body.y), 0, patrol_seconds=600)
            assert party(db, world, city, catalog).protection.forfeited_us is None
            result = dispatch(db, world, actor, uuid4(), body)
            mission = db.get(Mission, UUID(result.result['mission_id']))
            order = db.get(InterceptionOrder, (wid, mission.id))
            assert mission.kind == 'intercept' and mission.status == 'outbound' and mission.step == 0
            assert decode(mission) == plan and order.patrol_seconds == 600
            assert mission.due_us == plan.durations_us[0] and mission.supplies
            assert (order.x, order.y) == plan.points[plan.turn_index]
            assert (order.observed_x, order.observed_y) == decode(target).points[target.step]
            assert ((order.x, order.y) != (order.observed_x, order.observed_y)) is ambush
            assert order.anchor().target_mission_id == target.id
            assert order.plan_hash == mission.plan_hash and order.target_plan_hash == target.plan_hash
            after = snapshot(db, wid, cid, body.army_id)
            assert after[1] == 'deployed' and after[2] == before[2]+1
            # Deploying releases unused city military buffers into spendable
            # balances. Conservation must include those actual reservations.
            state = load_state(db, world, city, catalog)
            assert {r: total_before[r]-state.total(r) for r in plan.costs} == {
                r: cost*Q for r, cost in plan.costs.items()}
            entries = dict(db.execute(select(Ledger.resource, Ledger.delta).where(
                Ledger.world_id == wid, Ledger.correlation_id == mission.id)).all())
            assert entries == {r: -cost for r, cost in plan.costs.items() if cost}
            assert (target.step, target.due_us, dict(target.supplies), target.plan_hash) == target_state
            assert latest(db, world, cid, did).action == 'hostile_dispatch'
            assert party(db, world, city, catalog).protection.forfeited_us == 0
            notices = list(db.scalars(select(Outbox).where(Outbox.world_id == wid,
                Outbox.revision == after[2])))
            assert len(notices) == 1 and notices[0].account_id == actor
            assert notices[0].payload == {'entity_id': str(mission.id)}
            db.rollback()
        with sessions() as db:
            assert snapshot(db, wid, cid, body.army_id) == before


@pytest.mark.parametrize('variant,detail', [
    ('hidden', 'interception_target_not_found'), ('unknown', 'interception_target_not_found'),
    ('own', 'interception_target_not_found'), ('pair', 'diplomatic_state_conflict'),
    ('world_revision', 'revision_conflict'), ('foreign_army', 'army_not_found'),
    ('bounds', 'interception_patrol_bounds'), ('inactive', 'interception_not_active'),
    ('treaty', 'hostile_action_denied'),
])
def test_denied_dispatch_cannot_charge_reserve_forfeit_or_notify(variant, detail):
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, cid, did, actor, body = setup(operator, attacker, defender,
            visible=variant != 'hidden', enabled=variant != 'inactive')
        if variant == 'own':
            own = owned_army(attacker, wid, body.army_id, 1, 'Own physical scout')
            sent = command(attacker, f'/{wid}/missions/scout', {'army_id': own, 'x': body.x, 'y': body.y})
            assert sent.status_code == 200, sent.text
            body = body.model_copy(update={'target_mission_id': UUID(sent.json()['result']['mission_id'])})
        if variant == 'treaty':
            proposal = act(attacker, wid, did, 'propose', 3, relation='non_aggression')
            assert proposal.status_code == 200, proposal.text
            pid = proposal.json()['result']['relation']['proposal']['id']
            accepted = act(defender, wid, cid, 'accept', 4, proposal_id=pid)
            assert accepted.status_code == 200, accepted.text
        with sessions() as db:
            world = db.get(World, wid)
            if variant == 'unknown':
                body = body.model_copy(update={'target_mission_id': uuid4()})
            elif variant == 'pair':
                body = body.model_copy(update={'expected_pair_revision': 2})
            elif variant == 'world_revision':
                body = body.model_copy(update={'expected_revision': 0})
            elif variant == 'foreign_army':
                body = body.model_copy(update={'army_id': db.get(Mission, body.target_mission_id).army_id})
            elif variant == 'bounds':
                body = body.model_copy(update={'patrol_seconds': 3601})
            aid = db.scalar(select(Army.id).where(Army.world_id == wid, Army.city_id == cid, Army.kind == 'field'))
            before = snapshot(db, wid, cid, aid)
            with pytest.raises(HTTPException) as denied:
                dispatch(db, world, actor, uuid4(), body)
            assert denied.value.detail == detail
            db.flush()
            assert snapshot(db, wid, cid, aid) == before


def test_interrupted_after_actual_paid_launch_rolls_back_every_owned_fact_then_retry_succeeds():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, cid, _, actor, body = setup(operator, attacker, defender)
        key = uuid4()
        with sessions() as db:
            before = snapshot(db, wid, cid, body.army_id)
        with pytest.raises(RuntimeError, match='interrupted'), sessions.begin() as db:
            with patch('app.diplomacy.interception_dispatch.notify', side_effect=RuntimeError('interrupted')):
                dispatch(db, db.get(World, wid), actor, key, body)
        with sessions() as db:
            assert snapshot(db, wid, cid, body.army_id) == before
            result = dispatch(db, db.get(World, wid), actor, key, body)
            mission = db.get(Mission, UUID(result.result['mission_id']))
            assert db.get(InterceptionOrder, (wid, mission.id)) is not None
            assert snapshot(db, wid, cid, body.army_id)[2] == before[2]+1
            db.rollback()


def test_actual_owned_order_limit_rejects_second_launch_before_any_reservation():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, cid, _, actor, body = setup(operator, attacker, defender, active=1)
        second = UUID(owned_army(attacker, wid, body.army_id, 1, 'Second waiting field force'))
        with sessions() as db:
            world = db.get(World, wid)
            dispatch(db, world, actor, uuid4(), body)
            before = snapshot(db, wid, cid, second)
            with pytest.raises(HTTPException) as denied:
                dispatch(db, world, actor, uuid4(), body.model_copy(update={
                    'army_id': second, 'expected_pair_revision': 4}))
            assert denied.value.detail == 'interception_capacity'
            db.flush()
            assert snapshot(db, wid, cid, second) == before
            db.rollback()


@pytest.mark.parametrize('field,value', [('confirm_losses', 1), ('confirm_losses', False),
    ('patrol_seconds', True), ('patrol_seconds', 1.5), ('patrol_seconds', -1),
    ('x', True), ('y', 256), ('expected_pair_revision', True), ('expected_revision', True),
    ('expected_revision', 1.5), ('price', 0)])
def test_strict_internal_command_never_accepts_coerced_confirmation_time_or_extra_fields(field, value):
    data = dict(army_id=uuid4(), target_mission_id=uuid4(), x=1, y=1,
        patrol_seconds=600, expected_pair_revision=3, confirm_losses=True)
    data[field] = value
    with pytest.raises(ValidationError):
        InterceptionCommand.model_validate(data)
