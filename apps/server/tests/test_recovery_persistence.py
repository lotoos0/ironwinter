"""Actual raid settlement with explicit source/strength/clock boundary fixtures.

This verifies receipt/transaction/projection, not normal paid army acquisition.
Fixture troops are ledgered; no response/result bodies or losses are mocked.
"""
from contextlib import nullcontext
from datetime import UTC, datetime
import subprocess
import sys
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.cities.models import City
from app.combat.engine import Stack
from app.combat.models import Battle
from app.content import Catalog, catalog_id, load_catalog
from app.database import sessions
from app.diplomacy.models import RelationEvent
from app.diplomacy.protection_models import BattleRecovery
from app.diplomacy.recovery_service import record
from app.economy.kernel import replan_city
from app.economy.engine import Trace
from app.economy.persistence import load_state, save_state
from app.military.models import Army, UnitLedger, UnitStack
from app.npc.raid_combat import fight
from app.npc.raids import Raid
from app.npc.service import stacks_adapter
from app.simulation.clock import game_time
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_city import admin_command, command, player
from tests.test_raids import advance
from tests.test_relations_api import act, discover

HOUR_US = 3600 * 1000000
RECOVERY = '43457f2063dcbed8d3b86281fab4ca2a01c71771ab7ae31bcb1f092513fa537d'


def scenario(operator, *, speed=1, version='recovery-1', owner=None, peer=None):
    owner = owner or operator
    source = patch('app.worlds.service.load_catalog', return_value=load_catalog(version)) if version == 'recovery-1' else nullcontext()
    with source:
        created = admin_command(operator, '/worlds', {'name': 'Recovery receipt boundary', 'mode': 'public',
            'ruleset': 'diplomacy-1', 'speed': speed, 'reason': 'Isolated recovery transaction acceptance'})
    assert created.status_code == 201, created.text
    wid = UUID(created.json()['world_id'])
    joined = command(owner, f'/{wid}/join', {'city_name': 'Recovery Owner City', 'faction': 'foundry'})
    assert joined.status_code == 200, joined.text
    cid = UUID(joined.json()['result']['city_id'])
    with sessions.begin() as db:
        clock = db.get(WorldClock, wid)
        clock.game_us, clock.paused = game_time(clock, datetime.now(UTC)), True
    if peer is not None:
        joined = command(peer, f'/{wid}/join', {'city_name': 'Recovery Other City', 'faction': 'foundry'})
        assert joined.status_code == 200, joined.text
        other = UUID(joined.json()['result']['city_id'])
        discover(wid, owner, other)  # Explicit discovery boundary, not paid scouting.
    else:
        other = None
    with sessions() as db:
        raid = db.scalar(select(Raid).where(Raid.world_id == wid, Raid.city_id == cid))
        rid, warning = raid.id, raid.due_us
    advance(wid, warning)
    with sessions() as db:
        raid = db.get(Raid, rid)
        assert raid.phase == 'warning'
        launch = raid.due_us
    advance(wid, launch)
    with sessions() as db:
        raid = db.get(Raid, rid)
        assert raid.phase == 'outbound'
        return wid, cid, rid, raid.due_us, other


def heavy_boundary(target_city, *, morale=1000):
    def arrive(db, world, city, catalog, raid):
        if city.id == target_city:
            # Explicit stress fixture at the actual arrival; resolver, casualty
            # effects, immutable battle/round recording and receipt are real.
            city.population, city.workforce = 100, 60
            army = db.scalar(select(Army).where(Army.world_id == world.id,
                Army.city_id == city.id, Army.kind == 'garrison'))
            stack = db.get(UnitStack, (world.id, army.id, 'frost_riflemen'))
            if stack is None:
                stack = UnitStack(world_id=world.id, army_id=army.id, unit='frost_riflemen', count=0, wound_milli=0)
                db.add(stack)
            delta = 20-stack.count
            stack.count, stack.wound_milli = 20, 0
            db.flush()
            if delta:
                db.add(UnitLedger(world_id=world.id, army_id=army.id, unit=stack.unit,
                    delta=delta, reason='recovery_boundary_fixture', correlation_id=raid.id, game_us=raid.changed_us))
            raid.units = stacks_adapter.dump_python((Stack('raiders', 'heavy_gunners', 200),), mode='json')
            state = load_state(db, world, city, catalog)
            # Long fixed-speed grace may leave this deliberately undeveloped
            # fixture demoralized. Immediate retreat with zero deaths must NOT
            # qualify; establish an explicit fighting (not paid) boundary.
            state.morale = morale
            save_state(db, world, city, catalog, state, Trace(), raid.id)
            replan_city(db, world, city, catalog)
        return fight(db, world, city, catalog, raid)
    return patch('app.npc.raid_combat.fight', side_effect=arrive)


def protection(client, wid):
    response = client.get(f'/api/v1/worlds/{wid}/diplomacy/protection')
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize('speed', [1, 5, 10])
def test_real_raid_recovery_scales_expires_and_survives_worker_retry(speed):
    with player(admin=True) as operator:
        wid, cid, rid, arrival, _ = scenario(operator, speed=speed)
        with heavy_boundary(cid):
            advance(wid, arrival)
        state = protection(operator, wid)
        assert state['kind'] == 'recovery' and state['remaining_real_us'] == 24*HOUR_US
        assert state['until_us'] == arrival+24*HOUR_US*speed
        with sessions() as db:
            raid = db.get(Raid, rid)
            receipt = db.get(BattleRecovery, (wid, raid.battle_id))
            assert receipt and receipt.issued_us == arrival and receipt.until_us == state['until_us']
            assert receipt.lost_manpower >= 10 and receipt.lost_hp_milli*2 >= receipt.initial_hp_milli
            assert receipt.catalog_id == RECOVERY
            bid = raid.battle_id
            world, city = db.get(World, wid), db.get(City, cid)
            assert record(db, world, city, world_catalog(db, world), db.get(Battle, bid), receipt.world_revision) is receipt
        replay = operator.get(f'/api/v1/worlds/{wid}/reports/{bid}/replay')
        assert replay.status_code == 200 and replay.json()['matches']
        subprocess.run([sys.executable, '-c',
            f"from uuid import UUID; from app.worker import process_world; process_world(UUID('{wid}'))"],
            check=True, timeout=60)
        with sessions.begin() as db:
            assert db.scalar(select(func.count()).select_from(BattleRecovery).where(BattleRecovery.world_id == wid)) == 1
            db.get(WorldClock, wid).game_us = state['until_us']-1
        assert protection(operator, wid)['kind'] == 'recovery'
        assert protection(operator, wid)['remaining_real_us'] == 1
        with sessions.begin() as db:
            db.get(WorldClock, wid).game_us = state['until_us']
        assert protection(operator, wid)['kind'] is None


def test_recovery_after_forfeiture_is_cancelled_by_later_same_time_war_without_renewing_beginner():
    with player(admin=True) as operator, player() as owner, player() as peer:
        wid, cid, _, arrival, other = scenario(operator, owner=owner, peer=peer)
        assert act(owner, wid, other, 'declare_war', 0).status_code == 200
        with heavy_boundary(cid):
            advance(wid, arrival)
        assert protection(owner, wid)['kind'] == 'recovery'
        assert protection(peer, wid)['kind'] != 'recovery'
        # Peace preserves granted recovery; a later war at this exact timestamp
        # must forfeit it using the actual world revision, not timestamp/UUID.
        peace = act(owner, wid, other, 'propose', 1, relation='neutral')
        assert peace.status_code == 200, peace.text
        pid = peace.json()['result']['relation']['proposal']['id']
        assert act(peer, wid, cid, 'accept', 2, proposal_id=pid).status_code == 200
        assert protection(owner, wid)['kind'] == 'recovery'
        assert act(owner, wid, other, 'declare_war', 3).status_code == 200
        assert protection(owner, wid)['kind'] is None
        assert protection(owner, wid)['forfeited_us'] == arrival
        peace = act(owner, wid, other, 'propose', 4, relation='neutral')
        assert peace.status_code == 200, peace.text
        pid = peace.json()['result']['relation']['proposal']['id']
        assert act(peer, wid, cid, 'accept', 5, proposal_id=pid).status_code == 200
        assert protection(owner, wid)['kind'] is None
        with sessions() as db:
            receipt = db.scalar(select(BattleRecovery).where(BattleRecovery.world_id == wid))
            war = db.scalar(select(RelationEvent).where(RelationEvent.world_id == wid,
                RelationEvent.action == 'declare_war').order_by(RelationEvent.world_revision.desc()))
            assert war.issued_us == receipt.issued_us and war.world_revision > receipt.world_revision


def test_post_receipt_interruption_rolls_back_battle_losses_and_recovery_before_same_event_retry():
    with player(admin=True) as operator:
        wid, cid, rid, arrival, _ = scenario(operator)
        def interrupted(*args, **kwargs):
            receipt = record(*args, **kwargs)
            assert receipt is not None
            raise RuntimeError('Interruption after recovery evidence')
        with pytest.raises(RuntimeError, match='Interruption after recovery'), heavy_boundary(cid), \
                patch('app.diplomacy.recovery_service.record', side_effect=interrupted):
            advance(wid, arrival)
        with sessions() as db:
            assert db.get(Raid, rid).phase == 'outbound' and db.get(Raid, rid).battle_id is None
            assert db.scalar(select(func.count()).select_from(BattleRecovery).where(BattleRecovery.world_id == wid)) == 0
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id == wid)) == 0
            assert db.scalar(select(func.count()).select_from(UnitLedger).where(UnitLedger.world_id == wid,
                UnitLedger.reason.in_(['recovery_boundary_fixture', 'battle_casualties']))) == 0
        with heavy_boundary(cid):
            advance(wid, arrival)
        assert protection(operator, wid)['kind'] == 'recovery'


def test_receipt_is_immutable_and_native_battle_owner_scope_cannot_be_forged():
    with player(admin=True) as operator, player() as peer:
        wid, cid, _, arrival, other = scenario(operator, peer=peer)
        with heavy_boundary(cid):
            advance(wid, arrival)
        with sessions() as db:
            receipt = db.scalar(select(BattleRecovery).where(BattleRecovery.world_id == wid))
            values = {column.name: getattr(receipt, column.name) for column in BattleRecovery.__table__.columns}
            original = db.get(Battle, receipt.battle_id)
            battle_values = {column.name: getattr(original, column.name) for column in Battle.__table__.columns}
            peer_army = db.scalar(select(Army).where(Army.world_id == wid, Army.city_id == other, Army.kind == 'garrison'))
            battle_values.update(id=uuid4(), city_id=other, account_id=peer_army.account_id, army_id=peer_army.id)
            values.update(battle_id=battle_values['id'], world_revision=receipt.world_revision+100000)
        for operation in ['UPDATE battle_recoveries SET until_us=until_us+1', 'DELETE FROM battle_recoveries']:
            with pytest.raises(DBAPIError), sessions.begin() as db:
                db.execute(text(operation+' WHERE world_id=:wid'), {'wid': wid})
        # Labelled native-FK fixture: a different owned battle cannot be attached
        # to this city's receipt, even with valid world/catalog/anchor references.
        with pytest.raises(IntegrityError), sessions.begin() as db:
            db.add(Battle(**battle_values))
            db.flush()
            db.add(BattleRecovery(**values))
            db.flush()
        with sessions() as db:
            world = db.get(World, wid)
            with pytest.raises(ValueError, match='actual battle owner'):
                record(db, world, db.get(City, cid), load_catalog('diplomacy-1'),
                    db.get(Battle, original.id), receipt.world_revision)
            with pytest.raises(ValueError, match='actual battle owner'):
                record(db, world, db.get(City, other), world_catalog(db, world),
                    db.get(Battle, original.id), receipt.world_revision)
        assert peer.get(f'/api/v1/worlds/{wid}/reports/{original.id}').status_code == 404
        own = peer.get(f'/api/v1/worlds/{wid}/diplomacy/protection?city_id={cid}').json()
        assert own['kind'] != 'recovery'


def test_retained_diplomacy_snapshot_does_not_gain_recovery_and_new_policy_is_strict():
    assert catalog_id(load_catalog('recovery-1')) == RECOVERY
    assert catalog_id(load_catalog('diplomacy-1')) == 'c509fbcd8650dbaed1c1a0cc68ae2ff30fee74df231e623942bc6b9a72603f3a'
    invalid = load_catalog('recovery-1').model_dump(exclude_unset=True)
    invalid.pop('protection')
    with pytest.raises(ValueError, match='Recovery requires'):
        Catalog.model_validate(invalid)
    with player(admin=True) as operator:
        assert admin_command(operator, '/worlds', {'name': 'Unactivated recovery policy', 'ruleset': 'recovery-1',
            'reason': 'Source policy must remain gated'}).status_code == 422
        wid, cid, _, arrival, _ = scenario(operator, version='diplomacy-1')
        with heavy_boundary(cid):
            advance(wid, arrival)
        assert protection(operator, wid)['kind'] is None
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(BattleRecovery).where(BattleRecovery.world_id == wid)) == 0


def test_actual_retreat_without_casualties_cannot_manufacture_recovery():
    with player(admin=True) as operator:
        wid, cid, rid, arrival, _ = scenario(operator)
        with heavy_boundary(cid, morale=100):
            advance(wid, arrival)
        with sessions() as db:
            battle = db.get(Battle, db.get(Raid, rid).battle_id)
            assert battle.result['winner'] == 'attacker' and battle.result['reason'] == 'retreat'
            assert not battle.effects['units_lost']
            assert db.get(BattleRecovery, (wid, battle.id)) is None
        assert protection(operator, wid)['kind'] is None
