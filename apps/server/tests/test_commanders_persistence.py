from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.cities.models import City
from app.commanders import engine, persistence
from app.commanders.models import Commander, CommanderReward, EquipmentLedger, EquipmentStock
from app.database import sessions
from app.military.models import Army
from app.worlds.models import World
from tests.test_city import command, player
from tests.test_commanders_engine import rules
from tests.test_military import setup


def row(db, wid, cid, **changes):
    city, world = db.get(City, cid), db.get(World, wid)
    values = dict(id=uuid4(), world_id=wid, city_id=cid, account_id=city.account_id,
        catalog_id=world.catalog_id, call_sign='candidate_0', rarity='common',
        base_attributes=dict.fromkeys(engine.ATTRIBUTES, 10), recruited_us=0,
        experience=0, skills={}, equipment={}, role=None, army_id=None,
        condition='ready', unavailable_until_us=0)
    values.update(changes)
    return Commander(**values)


def test_owned_load_and_database_assignment_constraints():
    with player(admin=True) as operator:
        wid, cid = setup(operator)
        wid2, cid2 = setup(operator)
        with sessions.begin() as db:
            army = db.scalar(select(Army).where(Army.world_id == wid, Army.city_id == cid))
            army_id = army.id
            commander = row(db, wid, cid, role='army', army_id=army_id)
            identifier = commander.id
            db.add(commander)
        with sessions() as db:
            assert persistence.own(db, db.get(World, wid), db.get(City, cid), identifier).id == identifier
            with pytest.raises(HTTPException) as denied:
                persistence.own(db, db.get(World, wid2), db.get(City, cid2), identifier)
            assert denied.value.status_code == 404
        for changes in [dict(role='army', army_id=army_id),
                        dict(role=None, army_id=army_id),
                        dict(experience=-1), dict(experience=240101),
                        dict(condition='captured', unavailable_until_us=0),
                        dict(base_attributes={**dict.fromkeys(engine.ATTRIBUTES, 10), 'bonus': 999})]:
            with pytest.raises(IntegrityError):
                with sessions.begin() as db:
                    db.add(row(db, wid, cid, **changes))
        with sessions.begin() as db:
            db.add(row(db, wid, cid, role='research'))
        with pytest.raises(IntegrityError):
            with sessions.begin() as db:
                db.add(row(db, wid, cid, role='research'))
        with pytest.raises(IntegrityError):
            with sessions.begin() as db:
                db.add(row(db, wid2, cid2, role='army', army_id=army_id))


def test_action_rewards_are_durable_diminishing_and_atomic():
    content = rules()
    with player(admin=True) as operator:
        wid, cid = setup(operator)
        with sessions.begin() as db:
            commander = row(db, wid, cid)
            identifier = commander.id
            db.add(commander)
        event = uuid4()
        with sessions.begin() as db:
            db.scalar(select(World).where(World.id == wid).with_for_update())
            assert persistence.award(db, db.get(Commander, identifier), content,
                event_id=event, source='raider_camp', base_xp=100, game_us=100) == 100
        with sessions.begin() as db:
            commander = db.get(Commander, identifier)
            assert persistence.award(db, commander, content, event_id=event,
                source='raider_camp', base_xp=100, game_us=100) == 0
            assert persistence.award(db, commander, content, event_id=uuid4(),
                source='raider_camp', base_xp=100, game_us=101) == 50
        with pytest.raises(RuntimeError, match='interrupt'):
            with sessions.begin() as db:
                assert persistence.award(db, db.get(Commander, identifier), content,
                    event_id=uuid4(), source='raider_camp', base_xp=100, game_us=102) == 33
                raise RuntimeError('interrupt')
        with sessions() as db:
            assert db.get(Commander, identifier).experience == 150
            assert db.scalar(select(func.count()).select_from(CommanderReward).where(
                CommanderReward.commander_id == identifier)) == 2
        with sessions.begin() as db:
            assert persistence.award(db, db.get(Commander, identifier), content,
                event_id=uuid4(), source='raider_camp', base_xp=100, game_us=24 * engine.HOUR_US) == 100


def test_equipment_ledger_and_commander_save_rollback_together_and_deployment_is_locked():
    content = rules()
    with player(admin=True) as operator:
        wid, cid = setup(operator)
        with sessions.begin() as db:
            army = db.scalar(select(Army).where(Army.world_id == wid, Army.city_id == cid))
            commander = row(db, wid, cid, role='army', army_id=army.id)
            identifier, aid = commander.id, army.id
            db.add(commander)
            # Explicit persistence fixture, not an activated recipe or grant API.
            persistence.save_inventory(db, db.get(City, cid), content, {'field_rifle': 1},
                reason='test_fixture', correlation_id=uuid4(), game_us=0)
        with pytest.raises(RuntimeError, match='interrupt'):
            with sessions.begin() as db:
                commander, city = db.get(Commander, identifier), db.get(City, cid)
                state, inventory = persistence.load(commander, content), persistence.inventory(db, city)
                engine.equip(state, content, 'field_rifle', inventory)
                persistence.save(commander, state, content)
                persistence.save_inventory(db, city, content, inventory,
                    reason='equip', correlation_id=uuid4(), game_us=1)
                db.flush()
                raise RuntimeError('interrupt')
        with sessions.begin() as db:
            commander, city = db.get(Commander, identifier), db.get(City, cid)
            assert commander.equipment == {} and persistence.inventory(db, city) == {'field_rifle': 1}
            assert db.scalar(select(func.count()).select_from(EquipmentLedger).where(
                EquipmentLedger.world_id == wid)) == 1
            state, inventory = persistence.load(commander, content), persistence.inventory(db, city)
            engine.equip(state, content, 'field_rifle', inventory)
            persistence.save(commander, state, content)
            persistence.save_inventory(db, city, content, inventory,
                reason='equip', correlation_id=uuid4(), game_us=1)
        with sessions.begin() as db:
            assert db.get(EquipmentStock, (wid, cid, 'field_rifle')).count == 0
            commander = db.get(Commander, identifier)
            assert commander.equipment == {'weapon': 'field_rifle'}
            persistence.require_stationed(db, commander)
            db.get(Army, aid).status = 'deployed'
            with pytest.raises(HTTPException) as denied:
                persistence.require_stationed(db, commander)
            assert denied.value.status_code == 409


def test_recovery_reload_preserves_progress_and_world_ownership():
    content = rules()
    with player(admin=True) as operator:
        wid, cid = setup(operator)
        with sessions.begin() as db:
            commander = row(db, wid, cid, experience=100,
                            skills={'warfare_training': 1}, equipment={'weapon': 'field_rifle'})
            identifier = commander.id
            state = persistence.load(commander, content)
            engine.incapacitate(state, content, 100, captured=True)
            persistence.save(commander, state, content)
            db.add(commander)
        until = 100 + 24 * engine.HOUR_US
        with sessions.begin() as db:
            commander = db.get(Commander, identifier)
            state = persistence.load(commander, content)
            engine.recover(state, content, until - 1)
            persistence.save(commander, state, content)
            assert commander.condition == 'captured'
        with sessions.begin() as db:
            commander = db.get(Commander, identifier)
            state = persistence.load(commander, content)
            engine.recover(state, content, until)
            persistence.save(commander, state, content)
        with sessions() as db:
            commander = db.get(Commander, identifier)
            assert commander.condition == 'ready' and commander.unavailable_until_us == 0
            assert commander.experience == 100 and commander.skills == {'warfare_training': 1}
            assert commander.equipment == {'weapon': 'field_rifle'}
            assert commander.role is None and commander.army_id is None
            state = persistence.load(commander, content)
            state.role, state.target = 'research', uuid4()
            with pytest.raises(ValueError, match='ownership'):
                persistence.save(commander, state, content)
            state = persistence.load(commander, content)
            state.base_attributes['warfare'] += 1
            with pytest.raises(ValueError, match='identity'):
                persistence.save(commander, state, content)


def test_same_world_foreign_owner_and_negative_equipment_are_rejected_by_database():
    with player(admin=True) as operator, player(admin=True) as other:
        wid, cid = setup(operator)
        joined = command(other, f'/{wid}/join', {'city_name': 'Other Commander Owner', 'faction': 'iron_rail'})
        assert joined.status_code == 200, joined.text
        with sessions() as db:
            other_city = db.scalar(select(City).where(City.world_id == wid, City.id != cid))
            foreign_army = db.scalar(select(Army).where(Army.world_id == wid, Army.city_id == other_city.id))
            foreign_aid, foreign_owner = foreign_army.id, other_city.account_id
            owner = db.get(City, cid).account_id
        for changes in [dict(role='army', army_id=foreign_aid), dict(account_id=foreign_owner)]:
            with pytest.raises(IntegrityError):
                with sessions.begin() as db:
                    db.add(row(db, wid, cid, **changes))
        for account, count in [(owner, -1), (foreign_owner, 1)]:
            with pytest.raises(IntegrityError):
                with sessions.begin() as db:
                    db.add(EquipmentStock(world_id=wid, city_id=cid,
                        account_id=account, item='field_rifle', count=count))
