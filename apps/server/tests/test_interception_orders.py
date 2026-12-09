"""Native accepted-fact constraints; NOT a public interception launch/battle.

Actual scout trips reserve provisions. One trip's classification and the hostile
event are explicit persistence fixtures until the real action is integrated.
"""
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4, uuid5

import pytest
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.cities.models import City
from app.content import Catalog, load_catalog, catalog_id
from app.database import sessions
from app.diplomacy.interception_models import InterceptionOrder
from app.diplomacy.models import RelationEvent
from app.diplomacy.relations import latest
from app.diplomacy.rules import InterceptionRules
from app.exploration.mission_queue import decode, apply_step
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.military.models import Army
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_city_attacks import prepared, at
from tests.test_city_attack_progression import owned_army


def catalog(enabled=True):
    base = load_catalog('commander-capture-1')
    if not enabled:
        return base
    data = base.model_dump(exclude_unset=True)
    data['version'] = 'interception-order-native-fixture'
    data['interception'] = {'algorithm': 'interception-1', 'maximum_active_orders': 16, 'maximum_patrol_seconds': 3600}
    return Catalog.model_validate(data)


def setup(operator, attacker, defender, *, enabled=True):
    with patch('app.worlds.service.load_catalog', return_value=catalog(enabled)):
        wid, a, d, aid = prepared(operator, attacker, defender)
    for client in [attacker, defender]:
        response = command(client, f'/{wid}/city/survival', {'setting': 1, 'automation': True, 'reserve_hours': 1,
            'priorities': ['heating', 'food', 'industry', 'civic', 'construction', 'extraction']})
        assert response.status_code == 200, response.text
    with sessions() as db:
        gid = db.scalar(select(Army.id).where(Army.world_id == wid, Army.city_id == d, Army.kind == 'garrison'))
        apos, dpos = db.get(CityPosition, (wid, a)), db.get(CityPosition, (wid, d))
        apoint, dpoint = (apos.x, apos.y), (dpos.x, dpos.y)
    did = owned_army(defender, wid, gid, 1, 'Native target formation')
    extra = owned_army(defender, wid, gid, 1, 'Other actual target formation')
    mids = []
    for client, army, point in [(defender, did, apoint), (defender, extra, apoint), (attacker, str(aid), dpoint)]:
        result = command(client, f'/{wid}/missions/scout', {'army_id': army, 'x': point[0], 'y': point[1]})
        assert result.status_code == 200, result.text
        mids.append(result.json()['result']['mission_id'])
    from uuid import UUID
    return wid, UUID(mids[2]), UUID(mids[0]), UUID(mids[1])


def candidate(db, wid, mid, tid):
    db.scalar(select(World).where(World.id == wid).with_for_update())
    mission, target = db.get(Mission, mid), db.get(Mission, tid)
    # Explicit native classification fixture: public launch still rejects this
    # kind. The accepted row must bind the actual paid trip's owner/hash/time.
    mission.kind = 'intercept'
    clock = db.get(WorldClock, wid)
    assert clock.game_us == mission.started_us == target.started_us
    clock.revision += 1
    previous = latest(db, db.get(World, wid), mission.city_id, target.city_id)
    event = RelationEvent(id=uuid5(mid, 'hostile-dispatch'), world_id=wid, catalog_id=mission.catalog_id,
        first_city_id=min(mission.city_id, target.city_id), second_city_id=max(mission.city_id, target.city_id),
        actor_city_id=mission.city_id, actor_account_id=mission.account_id, relation='hostile', action='hostile_dispatch',
        pair_revision=previous.pair_revision+1, world_revision=clock.revision, issued_us=mission.started_us,
        proposal_id=None, proposer_city_id=None, proposed_relation=None)
    db.add(event)
    db.flush()
    point = decode(target).points[target.step]
    return dict(world_id=wid, mission_id=mid, city_id=mission.city_id, account_id=mission.account_id, army_id=mission.army_id,
        catalog_id=mission.catalog_id, plan_hash=mission.plan_hash, target_mission_id=tid, target_city_id=target.city_id,
        target_account_id=target.account_id, target_army_id=target.army_id, target_kind=target.kind,
        target_started_us=target.started_us, target_plan_hash=target.plan_hash, relation_event_id=event.id,
        first_city_id=event.first_city_id, second_city_id=event.second_city_id, issued_us=mission.started_us,
        target_settled_us=target.settled_us, target_due_us=target.due_us, target_step=target.step,
        observed_x=point[0], observed_y=point[1], x=point[0], y=point[1], patrol_seconds=600)


def test_native_order_is_durable_immutable_and_does_not_freeze_target_movement():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, mid, tid, _ = setup(operator, attacker, defender)
        with sessions.begin() as db:
            values = candidate(db, wid, mid, tid)
            order = InterceptionOrder(**values)
            db.add(order)
            db.flush()
            anchor = order.anchor()
            assert anchor.target_mission_id == tid and anchor.started_us == values['issued_us']
            # Retire only the explicit classification fixture. This is not a
            # claimed interception result, return, cargo grant or battle.
            mission = db.get(Mission, mid)
            mission.status, mission.outcome = 'completed', 'native_order_fixture'
            db.get(Army, mission.army_id).status = 'stationed'
        with sessions() as db:
            assert db.get(InterceptionOrder, (wid, mid)).anchor() == anchor
            due = db.get(Mission, tid).due_us
        at(wid, due)
        with sessions() as db:
            assert db.get(Mission, tid).step > values['target_step']
            assert db.get(InterceptionOrder, (wid, mid)).target_step == values['target_step']
        for operation in ['UPDATE interception_orders SET patrol_seconds=1', 'DELETE FROM interception_orders']:
            with sessions() as db:
                with pytest.raises(DBAPIError):
                    db.execute(text(operation+' WHERE world_id=:w AND mission_id=:m'), {'w': wid, 'm': mid})
                db.rollback()
        with sessions() as db:
            db.get(Mission, tid).plan_hash = '0'*64
            with pytest.raises(DBAPIError):
                db.flush()
            db.rollback()


def test_native_scope_chronology_current_observation_and_policy_substitution_matrix():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, mid, tid, other = setup(operator, attacker, defender)
        with sessions() as db:
            other_army = db.get(Mission, other).army_id
        cases = [('account_id', uuid4()), ('city_id', uuid4()), ('army_id', other_army),
            ('target_account_id', uuid4()), ('target_city_id', uuid4()), ('target_army_id', other_army),
            ('target_mission_id', other), ('catalog_id', catalog_id(load_catalog('city-combat-1'))),
            ('plan_hash', '0'*64), ('target_plan_hash', '0'*64), ('relation_event_id', uuid4()),
            ('first_city_id', uuid4()), ('relation_action', 'declare_war'), ('mission_kind', 'scout'),
            ('issued_us', -1), ('target_settled_us', 1), ('target_due_us', 1), ('target_step', 1),
            ('observed_x', 256), ('observed_y', -1), ('x', 256), ('y', -1), ('x', 1), ('y', 1),
            ('patrol_seconds', -1), ('patrol_seconds', 3601)]
        for field, value in cases:
            with sessions() as db:
                values = candidate(db, wid, mid, tid)
                values[field] = value
                db.add(InterceptionOrder(**values))
                with pytest.raises(DBAPIError), db.begin_nested():
                    db.flush()
                db.rollback()


def test_inactive_catalog_and_unintegrated_worker_never_execute_a_fake_interception():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, mid, tid, _ = setup(operator, attacker, defender, enabled=False)
        with sessions() as db:
            values = candidate(db, wid, mid, tid)
            db.add(InterceptionOrder(**values))
            with pytest.raises(DBAPIError, match='policy'):
                db.flush()
            db.rollback()
        with sessions() as db:
            mission, world = db.get(Mission, mid), db.get(World, wid)
            mission.kind = 'intercept'
            with pytest.raises(RuntimeError, match='not integrated'):
                apply_step(db, world, db.get(City, mission.city_id), world_catalog(db, world), mission)
            db.rollback()
        assert command(attacker, f'/{wid}/missions/scout', {'army_id': str(uuid4()), 'x': 1, 'y': 1, 'kind': 'intercept'}).status_code == 422


def test_competing_native_acceptance_persists_exactly_one_frozen_order():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, mid, tid, _ = setup(operator, attacker, defender)
        with sessions.begin() as db:
            values = candidate(db, wid, mid, tid)
        ready = Barrier(2)
        def accept():
            try:
                with sessions.begin() as db:
                    db.execute(text("SET LOCAL lock_timeout='5s'"))
                    ready.wait(timeout=10)
                    db.add(InterceptionOrder(**values))
                    db.flush()
                return 'created'
            except IntegrityError as error:
                assert error.orig.diag.constraint_name in {'interception_orders_pkey', 'uq_interception_dispatch_event'}
                return 'duplicate'
        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(lambda _: accept(), range(2)))
        assert sorted(results) == ['created', 'duplicate']
        with sessions.begin() as db:
            assert len(list(db.scalars(select(InterceptionOrder).where(InterceptionOrder.world_id == wid)))) == 1
            mission = db.get(Mission, mid)
            mission.status, mission.outcome = 'completed', 'native_order_fixture'
            db.get(Army, mission.army_id).status = 'stationed'


@pytest.mark.parametrize('bad', [{'maximum_patrol_seconds': True}, {'maximum_active_orders': False},
    {'maximum_patrol_seconds': 86401}, {'maximum_active_orders': 0}])
def test_strict_versioned_rules_require_actual_pvp_dependencies(bad):
    values = {'algorithm': 'interception-1', 'maximum_active_orders': 16, 'maximum_patrol_seconds': 3600}
    with pytest.raises(ValidationError):
        InterceptionRules.model_validate({**values, **bad})
    data = catalog().model_dump(exclude_unset=True)
    data.pop('city_combat')
    with pytest.raises(ValidationError):
        Catalog.model_validate(data)
    assert catalog_id(load_catalog('commander-capture-1')) == '7dd753d01685a4429b9378dfa1119816d374397fc80b2e8b960455f520efad3e'
