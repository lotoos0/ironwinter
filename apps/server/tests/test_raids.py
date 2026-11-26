import copy

import pytest
from sqlalchemy import func, select

from app.cities.models import Ledger
from app.military.models import Army, UnitLedger, UnitStack
from app.combat.models import Battle
from app.content import Catalog, catalog_id, load_catalog
from app.database import sessions
from app.economy.kernel import settle_timeline
from app.cities.models import City
from app.exploration.models import Observation
from app.npc.models import Camp
from app.npc.raids import Raid
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from app.worker import process_world
from app.weather.engine import HOUR_US
from tests.test_city import admin_command, command, player
from tests.test_military import recruit, setup
from tests.test_scout_missions import prepared
from tests.test_expeditions import attack
from app.exploration.missions import Mission
from app.exploration.mission_queue import decode
from app.economy.engine import INVENTORY_DENOMINATOR as Q


def advance(world, at):
    with sessions.begin() as db:
        db.get(WorldClock,world).game_us = at
    for _ in range(64):
        process_world(world)


def waiting(operator):
    world,city = setup(operator,ruleset='raids-1',speed=1)
    with sessions() as db:
        raid = db.scalar(select(Raid).where(Raid.world_id==world))
        return world,city,raid.id,raid.due_us


def test_raid_rules_preserve_legacy_catalog_hashes_and_reject_short_warning():
    old = load_catalog('frontier-1')
    assert old.npc.raids is None and 'raids' not in old.model_dump(exclude_unset=True)['npc']
    assert catalog_id(old) == '84fc4b863d689ce162b3e001b8074f18bfb99c2dc8af9d9d023d11c3205e1d81'
    current = load_catalog('raids-1')
    assert current.npc.raids.warning_real_hours == 6
    invalid = current.model_dump(exclude_unset=True)
    invalid['npc']['raids']['warning_real_hours'] = 0
    with pytest.raises(ValueError):
        Catalog.model_validate(invalid)


@pytest.mark.parametrize('speed',[1,5,10])
def test_city_grace_scales_in_real_hours_and_raid_intelligence_is_private(speed):
    with player(admin=True) as operator,player(admin=True) as other:
        world,city = setup(operator,ruleset='raids-1',speed=speed)
        with sessions() as db:
            raid = db.scalar(select(Raid).where(Raid.world_id==world))
            assert raid.phase == 'watching' and raid.camp_id is None
            assert raid.due_us-raid.changed_us == 72*speed*HOUR_US
        response = operator.get(f'/api/v1/worlds/{world}/npc/raids')
        assert response.status_code == 200 and response.json()['raids'][0]['origin'] is None
        assert other.get(f'/api/v1/worlds/{world}/npc/raids').status_code == 404
        assert command(other,f'/{world}/join',{'city_name':'Other raid observer','faction':'foundry'}).status_code == 200
        history = other.get(f'/api/v1/worlds/{world}/npc/raids').json()
        assert all(r['id'] != response.json()['raids'][0]['id'] for r in history['raids'])
        assert operator.get(f'/api/v1/worlds/{world}/npc/raids?limit=51').status_code == 422


def test_real_warning_departure_arrival_loss_replay_and_return_are_exactly_once():
    with player(admin=True) as operator:
        world,city,rid,warning = waiting(operator)
        advance(world,warning-1)
        with sessions() as db:
            assert db.get(Raid,rid).phase == 'watching'
        advance(world,warning)
        with sessions() as db:
            raid = db.get(Raid,rid)
            assert raid.phase == 'warning' and raid.due_us-warning == 6*HOUR_US
            camp_id,launch = raid.camp_id,raid.due_us
            camp = db.get(Camp,camp_id)
            assert db.get(Observation,(world,raid.account_id,camp.x,camp.y))
            count_before = sum(s['count'] for s in camp.units)
        advance(world,launch)
        with sessions() as db:
            raid = db.get(Raid,rid)
            assert raid.phase == 'outbound' and raid.units
            assert sum(s['count'] for s in raid.units)+sum(s['count'] for s in db.get(Camp,camp_id).units) == count_before
            arrival = raid.due_us
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.correlation_id==rid)) == 0
        advance(world,arrival)
        with sessions() as db:
            raid = db.get(Raid,rid)
            assert raid.phase == 'returning' and raid.outcome == 'city_breached' and raid.loot
            bid,return_at = raid.battle_id,raid.due_us
            stolen = raid.loot.copy()
            assert not db.get(Camp,camp_id).salvage
            entries = db.scalar(select(func.count()).select_from(Ledger).where(Ledger.correlation_id==rid,Ledger.reason=='npc_raid_loss'))
            assert entries == len(stolen)
            for resource,amount in stolen.items():
                assert db.scalar(select(func.sum(Ledger.delta)).where(Ledger.correlation_id==rid,Ledger.resource==resource)) == -amount
        response = operator.get(f'/api/v1/worlds/{world}/reports/{bid}/replay')
        assert response.status_code == 200 and response.json()['matches']
        advance(world,return_at)
        advance(world,return_at)
        with sessions() as db:
            raid = db.get(Raid,rid)
            assert raid.phase == 'completed' and not raid.units
            assert db.get(Camp,camp_id).salvage == stolen
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id==world)) == 1
            assert db.scalar(select(func.count()).select_from(Raid).where(Raid.world_id==world,Raid.phase!='completed')) == 1
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.correlation_id==rid,Ledger.reason=='npc_raid_loss')) == entries
        # Recover physically returned stolen cargo through a real player expedition.
        assert recruit(operator,world,count=10).status_code == 200
        assert admin_command(operator,f'/worlds/{world}/advance',{'seconds':18000,'reason':'Finish real recovery force recruitment'}).status_code == 200
        assert command(operator,f'/{world}/city/survival',{'setting':1,'automation':True,'reserve_hours':1,
            'priorities':['heating','food','construction','extraction','industry','civic']}).status_code == 200
        created = command(operator,f'/{world}/armies',{'name':'Cargo Recovery Patrol'})
        field = created.json()['result']['army_id']
        with sessions() as db:
            source = str(db.scalar(select(Army).where(Army.world_id==world,Army.kind=='garrison')).id)
        assert command(operator,f'/{world}/armies/transfer',{'source_id':source,'target_id':field,'unit':'frost_riflemen','count':9}).status_code == 200
        from uuid import UUID
        mid = attack(operator,world,UUID(field),camp_id)
        with sessions() as db:
            mission = db.get(Mission,mid)
            end = mission.started_us+decode(mission).duration_us
        advance(world,end)
        with sessions() as db:
            mission = db.get(Mission,mid)
            assert mission.outcome == 'victory' and mission.status == 'completed'
            assert mission.delivered['components'] == stolen['components']*Q
            assert not db.get(Camp,camp_id).salvage


def test_defeating_warned_source_cancels_departure_without_spawning_units_or_city_loss():
    with player(admin=True) as operator:
        world,_,rid,warning = waiting(operator)
        advance(world,warning)
        with sessions.begin() as db:
            raid = db.get(Raid,rid)
            camp = db.get(Camp,raid.camp_id)
            # Existing camp-defeat fixture, with respawn after scheduled departure.
            camp.phase,camp.units,camp.loot = 'ruins',[],{}
            camp.changed_us,camp.next_us = warning,warning+24*HOUR_US
            launch = raid.due_us
        advance(world,launch)
        with sessions() as db:
            raid = db.get(Raid,rid)
            assert raid.phase == 'completed' and raid.outcome == 'source_defeated'
            assert not raid.units and not raid.battle_id
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.correlation_id==rid)) == 0


def test_crash_after_raid_arrival_rolls_back_garrison_city_and_battle_before_retry():
    with player(admin=True) as operator:
        world,city,rid,warning = waiting(operator)
        advance(world,warning)
        with sessions() as db:
            launch = db.get(Raid,rid).due_us
        advance(world,launch)
        with sessions() as db:
            raid = db.get(Raid,rid)
            arrival,supplies = raid.due_us,copy.deepcopy(raid.supplies)
        with pytest.raises(RuntimeError,match='Crash after raid'):
            with sessions.begin() as db:
                current = db.get(World,world)
                settle_timeline(db,current,db.get(City,city),world_catalog(db,current),arrival)
                bid = db.get(Raid,rid).battle_id
                assert bid
                raise RuntimeError('Crash after raid')
        with sessions() as db:
            raid = db.get(Raid,rid)
            assert raid.phase == 'outbound' and raid.battle_id is None and raid.supplies == supplies
            assert db.get(Battle,bid) is None
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.correlation_id==rid)) == 0
        advance(world,arrival)
        with sessions() as db:
            assert db.get(Raid,rid).battle_id == bid


def test_actual_garrison_defends_and_field_troops_are_not_duplicated_into_city_battle():
    with player(admin=True) as operator:
        world,city,field,garrison,_ = prepared(operator,ruleset='raids-1',speed=1)
        with sessions() as db:
            raid = db.scalar(select(Raid).where(Raid.world_id==world))
            rid,warning = raid.id,raid.due_us
        advance(world,warning)
        with sessions() as db:
            launch = db.get(Raid,rid).due_us
        advance(world,launch)
        with sessions() as db:
            arrival = db.get(Raid,rid).due_us
        advance(world,arrival)
        with sessions() as db:
            raid = db.get(Raid,rid)
            battle = db.get(Battle,raid.battle_id)
            assert battle.kind == 'raid' and battle.army_id == garrison and battle.snapshot['source_side'] == 'defender'
            assert battle.snapshot['defender']['stacks'][0]['count'] == 1
            assert db.get(UnitStack,(world,field,'frost_riflemen')).count == 2
            lost = battle.effects['units_lost'].get('frost_riflemen',0)
            assert db.get(UnitStack,(world,garrison,'frost_riflemen')).count == 1-lost
            assert battle.effects['population_before']-battle.effects['population_after'] == battle.effects['population_lost'] == lost
            assert (db.scalar(select(func.sum(UnitLedger.delta)).where(UnitLedger.correlation_id==battle.id)) or 0) == -lost


def test_real_player_counter_expedition_defeats_warned_camp_and_cancels_raid():
    with player(admin=True) as operator:
        world,_,field,_,_ = prepared(operator,ruleset='raids-1',speed=1,recruits=10,field_units=9)
        with sessions() as db:
            raid = db.scalar(select(Raid).where(Raid.world_id==world))
            rid,warning = raid.id,raid.due_us
        advance(world,warning)
        with sessions() as db:
            raid = db.get(Raid,rid)
            assert raid.phase == 'warning'
            camp,launch = raid.camp_id,raid.due_us
        mid = attack(operator,world,field,camp)
        with sessions() as db:
            mission = db.get(Mission,mid)
            plan = decode(mission)
            arrival = mission.started_us+sum(plan.durations_us[:plan.turn_index])
            assert arrival < launch
        advance(world,arrival)
        with sessions() as db:
            mission = db.get(Mission,mid)
            assert mission.outcome == 'victory' and mission.battle_id
            assert db.get(Camp,camp).phase == 'ruins'
        advance(world,launch)
        with sessions() as db:
            raid = db.get(Raid,rid)
            assert raid.phase == 'completed' and raid.outcome == 'source_defeated' and raid.battle_id is None
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.correlation_id==rid)) == 0
            assert db.get(Mission,mid).status == 'completed' and db.get(Mission,mid).delivered
