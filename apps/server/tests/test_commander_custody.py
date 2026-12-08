"""Actual owned PvP capture with explicit source/strength/clock/gear fixtures."""
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.cities.models import City
from app.commanders.custody import record
from app.commanders.custody_models import CommanderCapture
from app.commanders.models import Commander
from app.commanders.persistence import save_inventory
from app.combat.models import Battle
from app.content import Catalog, load_catalog, catalog_id
from app.database import sessions
from app.diplomacy.attack_models import CityAttack
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.military.models import Army, UnitStack, UnitLedger
from app.economy.kernel import replan_city, settle_world
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_city import admin_command, command, player
from tests.test_city_attacks import prepared, send, at
from tests.test_commanders_api import acquire, listing


def exact_boundary(wid, timestamp):
    at(wid, timestamp)
    # Worker checkpoints can stop at the whole hour. Finish actual bounded
    # catch-up to the exact sub-hour command boundary before testing authority.
    for _ in range(128):
        with sessions.begin() as db:
            world = db.scalar(select(World).where(World.id == wid).with_for_update())
            if not settle_world(db, world, world_catalog(db, world), timestamp):
                return
    raise AssertionError('Actual exact-boundary catch-up did not drain')


def scenario(operator, attacker, defender, *, speed=1, source='commander-capture-1', force=200, loser='defender'):
    with patch('app.worlds.service.load_catalog', return_value=load_catalog(source)):
        wid, a, d, aid = prepared(operator, attacker, defender, speed=speed)
    with sessions.begin() as db:
        world = db.scalar(select(World).where(World.id == wid).with_for_update())
        stack = db.get(UnitStack, (wid, aid, 'frost_riflemen'))
        delta = force-stack.count
        stack.count = force
        db.add(UnitLedger(world_id=wid, army_id=aid, unit='frost_riflemen', delta=delta,
            reason='capture_strength_fixture', correlation_id=uuid4(), game_us=0))
        db.flush()
        replan_city(db, world, db.get(City, a), world_catalog(db, world))
        if loser == 'attacker':
            target = db.get(City, d)
            target.population, target.workforce = 2000, 1200
            gid = db.scalar(select(Army.id).where(Army.world_id == wid, Army.city_id == d, Army.kind == 'garrison'))
            stack = db.get(UnitStack, (wid, gid, 'frost_riflemen'))
            delta, stack.count = 1000-stack.count, 1000
            db.add(UnitLedger(world_id=wid, army_id=gid, unit='frost_riflemen', delta=delta,
                reason='capture_strength_fixture', correlation_id=uuid4(), game_us=0))
            db.flush()
            replan_city(db, world, target, world_catalog(db, world))
    for client in [attacker, defender]:
        response = command(client, f'/{wid}/city/survival', {'setting': 1, 'automation': True,
            'reserve_hours': 1, 'priorities': ['heating', 'food', 'industry', 'civic', 'construction', 'extraction']})
        assert response.status_code == 200, response.text
    owner, owner_city = (defender, d) if loser == 'defender' else (attacker, a)
    option = listing(owner, wid)['candidates'][0]
    bought = acquire(owner, wid, option['id'])
    assert bought.status_code == 200, bought.text
    cid = UUID(bought.json()['result']['commander_id'])
    with sessions.begin() as db:
        world = db.scalar(select(World).where(World.id == wid).with_for_update())
        city, catalog = db.get(City, owner_city), world_catalog(db, world)
        gid = aid if loser == 'attacker' else db.scalar(select(Army.id).where(
            Army.world_id == wid, Army.city_id == d, Army.kind == 'garrison'))
        item = next(iter(catalog.commanders.equipment))
        save_inventory(db, city, catalog.commanders, {item: 1}, reason='capture_gear_fixture', correlation_id=uuid4(), game_us=0)
    equipped = command(owner, f'/{wid}/commanders/change', {'commander_id': str(cid), 'action': 'equip', 'item': item})
    assert equipped.status_code == 200, equipped.text
    assigned = command(owner, f'/{wid}/commanders/change', {'commander_id': str(cid), 'action': 'assign', 'role': 'army', 'target_id': str(gid)})
    assert assigned.status_code == 200, assigned.text
    with patch('app.diplomacy.attacks.visible_at', return_value=True):
        sent = send(attacker, wid, aid, d)
    assert sent.status_code == 200, sent.text
    mid = UUID(sent.json()['result']['mission_id'])
    with sessions() as db:
        m = db.get(Mission, mid)
        due = m.started_us+sum(decode(m).durations_us[:decode(m).turn_index])
    return wid, a, d, cid, mid, due


@pytest.mark.parametrize('speed', [1, 5, 10])
def test_actual_capture_is_owned_immutable_once_only_and_expires_at_fixed_real_deadline(speed):
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, a, d, cid, mid, due = scenario(operator, attacker, defender, speed=speed)
        view = defender.get(f'/api/v1/worlds/{wid}/city').json()
        assert view['commander_capture_available'] is True
        assert view['commander_capture_rules']['release_real_hours'] == 24
        with sessions() as db:
            row = db.get(Commander, cid)
            original = (row.account_id, row.city_id, dict(row.base_attributes), dict(row.equipment))
        at(wid, due)
        with sessions() as db:
            receipt = db.scalar(select(CommanderCapture).where(CommanderCapture.world_id == wid))
            assert receipt is not None, db.get(CityAttack, (wid, mid)).outcome
            rid, bid, until = receipt.id, receipt.losing_battle_id, receipt.release_due_us
            assert receipt.commander_id == cid and receipt.city_id == d and receipt.captor_city_id == a
            assert receipt.captured_us == due and until-due == 24*3600*1000000*speed
            assert receipt.ransom_quantity == receipt.level*100000
            row = db.get(Commander, cid)
            assert (row.account_id, row.city_id, row.base_attributes, row.equipment) == original
            assert row.condition == 'captured' and row.army_id is None and row.role is None
            battle = db.get(Battle, bid)
            assert battle.effects['commander']['condition'] == 'captured'
            assert battle.effects['commander']['capture']['release_due_us'] == until
            assert row.experience == battle.effects['commander']['experience_gained']
        assert defender.get(f'/api/v1/worlds/{wid}/reports/{bid}/replay').json()['matches']
        assert attacker.get(f'/api/v1/worlds/{wid}/reports/{bid}').status_code == 404
        with sessions.begin() as db:
            world = db.scalar(select(World).where(World.id == wid).with_for_update())
            order = db.get(CityAttack, (wid, mid))
            assert record(db, world, world_catalog(db, world), order, db.get(Battle, bid), db.get(WorldClock, wid).revision).id == rid
        with sessions.begin() as db:
            with pytest.raises(DBAPIError), db.begin_nested():
                db.execute(text('UPDATE commander_captures SET ransom_quantity=ransom_quantity+1 WHERE world_id=:world'), {'world': wid})
            with pytest.raises(IntegrityError), db.begin_nested():
                receipt = db.get(CommanderCapture, (wid, rid))
                values = {column.name: getattr(receipt, column.name) for column in CommanderCapture.__table__.columns}
                values.update(id=uuid4(), city_id=a)
                db.execute(CommanderCapture.__table__.insert().values(**values))
        exact_boundary(wid, until-1)
        assert next(row for row in listing(defender, wid)['commanders'] if row['id'] == str(cid))['condition'] == 'captured'
        assignment = {'commander_id': str(cid), 'action': 'assign', 'role': 'industry', 'target_id': str(d)}
        denied = command(defender, f'/{wid}/commanders/change', assignment)
        assert denied.status_code == 409 and denied.json()['detail'] == 'commander_action_unavailable', denied.text
        denied = command(attacker, f'/{wid}/commanders/change', {**assignment, 'target_id': str(a)})
        assert denied.status_code == 404, denied.text
        exact_boundary(wid, until)
        assert next(row for row in listing(defender, wid)['commanders'] if row['id'] == str(cid))['condition'] == 'ready'
        assigned = command(defender, f'/{wid}/commanders/change', assignment)
        assert assigned.status_code == 200, assigned.text
        with sessions() as db:
            assert db.get(Commander, cid).condition == 'ready' and db.get(Commander, cid).role == 'industry'
            assert db.scalar(select(func.count()).select_from(CommanderCapture).where(CommanderCapture.world_id == wid)) == 1
        assert admin_command(attacker, '/worlds', {'name': 'Forbidden player capture world', 'ruleset': 'commander-capture-1',
            'reason': 'Ordinary players cannot create capture worlds'}).status_code == 403


def test_post_capture_interruption_rolls_back_battle_commander_and_receipt_before_retry():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, a, d, cid, mid, due = scenario(operator, attacker, defender)
        at(wid, due-1)
        with sessions() as db:
            before = (db.get(Commander, cid).experience, dict(db.get(Commander, cid).equipment))
        from app.commanders.custody import record as actual
        def interrupted(*args, **kwargs):
            receipt = actual(*args, **kwargs)
            if receipt is not None:
                raise RuntimeError('Injected after real custody evidence')
            return receipt
        with patch('app.commanders.custody.record', side_effect=interrupted), pytest.raises(RuntimeError, match='Injected'):
            at(wid, due)
        with sessions() as db:
            assert db.get(Commander, cid).condition == 'ready'
            assert (db.get(Commander, cid).experience, db.get(Commander, cid).equipment) == before
            assert db.scalar(select(func.count()).select_from(CommanderCapture).where(CommanderCapture.world_id == wid)) == 0
            assert db.get(CityAttack, (wid, mid)).outcome is None
        at(wid, due)
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(CommanderCapture).where(CommanderCapture.world_id == wid)) == 1


def test_retained_v26_actual_defeat_wounds_but_does_not_capture_or_change_catalog_hash():
    assert catalog_id(load_catalog('city-combat-1')) == '0c6f0c19f8087c57048d0a63d1a9f23688cc983fbd378c5c86e188c6d9d24fd1'
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, a, d, cid, mid, due = scenario(operator, attacker, defender, source='city-combat-1')
        view = defender.get(f'/api/v1/worlds/{wid}/city').json()
        assert view['commander_capture_available'] is False
        assert view['commander_capture_rules'] is None
        at(wid, due)
        with sessions() as db:
            assert db.get(Commander, cid).condition == 'wounded'
            assert db.scalar(select(func.count()).select_from(CommanderCapture).where(CommanderCapture.world_id == wid)) == 0


def test_actual_retreat_with_surviving_defenders_only_wounds_the_commander():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, a, d, cid, mid, due = scenario(operator, attacker, defender, force=40)
        at(wid, due)
        with sessions() as db:
            order = db.get(CityAttack, (wid, mid))
            battle = db.get(Battle, order.defender_battle_id)
            assert battle.result['winner'] == 'attacker'
            assert any(row['count'] for row in battle.result['defender_survivors'])
            assert db.get(Commander, cid).condition == 'wounded'
            assert db.scalar(select(func.count()).select_from(CommanderCapture).where(CommanderCapture.world_id == wid)) == 0


def test_actual_annihilated_attacker_records_the_defending_captor_and_keeps_private_owned_report():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, a, d, cid, mid, due = scenario(operator, attacker, defender, force=40, loser='attacker')
        at(wid, due)
        with sessions() as db:
            receipt = db.scalar(select(CommanderCapture).where(CommanderCapture.world_id == wid))
            assert receipt is not None
            order = db.get(CityAttack, (wid, mid))
            assert receipt.city_id == a and receipt.captor_city_id == d and receipt.commander_id == cid
            assert receipt.losing_battle_id == order.attacker_battle_id
            assert receipt.winning_battle_id == order.defender_battle_id
            assert receipt.lost_manpower == 40
            bid = receipt.losing_battle_id
            assert db.get(Commander, cid).condition == 'captured'
        assert attacker.get(f'/api/v1/worlds/{wid}/reports/{bid}/replay').json()['matches']
        assert defender.get(f'/api/v1/worlds/{wid}/reports/{bid}').status_code == 404


@pytest.mark.parametrize('dependency', ['city_combat', 'commanders'])
def test_capture_source_requires_actual_city_combat_and_commander_rules(dependency):
    data = load_catalog('commander-capture-1').model_dump(exclude_unset=True)
    data[dependency] = None
    with pytest.raises(ValueError, match='Commander capture requires'):
        Catalog.model_validate(data)
