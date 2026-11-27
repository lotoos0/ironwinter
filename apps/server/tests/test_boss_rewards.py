import copy
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.cities.models import City, Ledger
from app.combat.engine import Stack
from app.content import catalog_id, load_catalog
from app.database import sessions
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.economy.kernel import replan_city, settle_timeline
from app.exploration.geography import region
from app.npc.engine import sites
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.military.models import Army
from app.npc.boss_models import BossContribution, BossReward
from app.npc.boss_rewards import split_rewards
from app.npc.models import Camp
from app.npc.service import stacks_adapter
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_city import admin_command, command, player
from tests.test_expeditions import advance_to, attack
from tests.test_military import recruit
from tests.test_scout_missions import prepared, send


def test_boss_integer_shares_conserve_every_milli_unit_with_stable_ties_and_large_values():
    accounts = [UUID(int=n) for n in range(1,8)]
    for size in (1,7,1001,10**18):
        weights = {a:i+1 for i,a in enumerate(accounts)}
        result = split_rewards(weights,{'steel':size,'components':size+1})
        assert result == split_rewards(dict(reversed(list(weights.items()))),{'components':size+1,'steel':size})
        assert sum(r.get('steel',0) for r in result.values()) == size
        assert sum(r.get('components',0) for r in result.values()) == size+1
        assert all(amount>=0 for r in result.values() for amount in r.values())
    assert split_rewards({accounts[1]:1,accounts[0]:1},{'steel':1})[accounts[0]] == {'steel':1}
    with pytest.raises(ValueError):
        split_rewards({accounts[0]:0},{'steel':1})
    old = load_catalog('raids-1')
    assert all('cooperative' not in d for d in old.model_dump(exclude_unset=True)['npc']['camps'].values())
    assert catalog_id(old) == 'b956e5204ae2e82d0b9947836795d234ffc261963db0e6168053f54b06b534dd'
    for seed in (0,91,2**63-1):
        generated = sites(seed,cooperative=True)
        assert len(generated) == len({s.point for s in generated}) == 721
        assert sum(s.kind=='industrial_colossus' for s in generated) == 16


def complete(world,mid):
    with sessions() as db:
        mission = db.get(Mission,mid)
        end = mission.started_us+decode(mission).duration_us
    advance_to(world,end)


def cooperative_defeat(operator,other):
    world,city,field,garrison,body = prepared(operator,ruleset='expeditions-1',recruits=6,field_units=5)
    assert command(other,f'/{world}/join',{'city_name':'Cooperative Partner Hearth','faction':'foundry'}).status_code == 200
    other_city = UUID(other.get(f'/api/v1/worlds/{world}/city').json()['id'])
    with sessions.begin() as db:
        first = db.get(CityPosition,(world,city))
        second = db.get(CityPosition,(world,other_city))
        # Nearby legal city positions and weakened escort fixture keep the integration fast.
        second.x,second.y = first.x+10 if first.x<238 else first.x-10,first.y
        db.get(City,other_city).region = region((second.x,second.y))
        boss = db.scalar(select(Camp).where(Camp.world_id==world,Camp.kind=='industrial_colossus').order_by(Camp.id).limit(1))
        boss.x,boss.y = first.x+4,first.y+3
        boss.units = stacks_adapter.dump_python((Stack('npc:frost_riflemen','frost_riflemen',4),),mode='json')
        boss_id,bx,by = boss.id,boss.x,boss.y
        current = db.get(World,world)
        replan_city(db,current,db.get(City,other_city),world_catalog(db,current))
    assert command(other,f'/{world}/city/construction',{'plot':2,'building':'barracks'}).status_code == 200
    assert admin_command(operator,f'/worlds/{world}/advance',{'seconds':600,'reason':'Finish cooperative partner barracks'}).status_code == 200
    assert recruit(other,world,count=10).status_code == 200
    assert admin_command(operator,f'/worlds/{world}/advance',{'seconds':18000,'reason':'Finish actual cooperative partner troops'}).status_code == 200
    with sessions() as db:
        target = db.get(WorldClock,world).game_us
    advance_to(world,target)
    assert command(other,f'/{world}/city/survival',{'setting':1,'automation':True,'reserve_hours':1,
        'priorities':['heating','food','construction','extraction','industry','civic']}).status_code == 200
    created = command(other,f'/{world}/armies',{'name':'Boss Cooperation Force'})
    other_field = UUID(created.json()['result']['army_id'])
    with sessions() as db:
        other_garrison = db.scalar(select(Army).where(Army.world_id==world,Army.city_id==other_city,Army.kind=='garrison')).id
    assert command(other,f'/{world}/armies/transfer',{'source_id':str(other_garrison),'target_id':str(other_field),'unit':'frost_riflemen','count':9}).status_code == 200
    for client,army in ((operator,field),(other,other_field)):
        scout = send(client,world,{'army_id':str(army),'x':bx,'y':by})
        complete(world,scout)
    assert command(operator,f'/{world}/armies/transfer',{'source_id':str(field),'target_id':str(garrison),'unit':'frost_riflemen','count':4}).status_code == 200
    first_attack = attack(operator,world,field,boss_id)
    complete(world,first_attack)
    with sessions() as db:
        assert db.get(Camp,boss_id).phase == 'active'
        assert db.scalar(select(func.count()).select_from(BossContribution).where(BossContribution.world_id==world)) == 1
        assert db.scalar(select(func.count()).select_from(BossReward).where(BossReward.world_id==world)) == 0
    last_attack = attack(other,world,other_field,boss_id)
    complete(world,last_attack)
    with sessions() as db:
        assert db.get(Camp,boss_id).phase == 'ruins'
        assert db.get(Mission,last_attack).outcome == 'victory' and not db.get(Mission,last_attack).delivered
        rewards = list(db.scalars(select(BossReward).where(BossReward.world_id==world)))
        assert len(rewards) == 2
        assert all(r.remaining and r.remaining == r.original for r in rewards)
    return world,city,field,boss_id


def claim(client,world,army,reward,key=None):
    response = command(client,f'/{world}/missions/boss-claim',{'army_id':str(army),'reward_id':str(reward)},key)
    assert response.status_code == 200,response.text
    return UUID(response.json()['result']['mission_id'])


def test_two_players_share_actual_boss_effort_then_collect_only_owned_cargo_and_deliver_physically():
    with player(admin=True) as operator,player(admin=True) as other:
        world,_,field,boss = cooperative_defeat(operator,other)
        mine = operator.get(f'/api/v1/worlds/{world}/npc/boss-rewards').json()
        theirs = other.get(f'/api/v1/worlds/{world}/npc/boss-rewards').json()
        assert len(mine) == len(theirs) == 1 and mine[0]['id'] != theirs[0]['id']
        reward = UUID(mine[0]['id'])
        assert command(other,f'/{world}/missions/boss-claim',{'army_id':str(field),'reward_id':str(reward)}).status_code == 404
        assert command(operator,f'/{world}/missions/boss-claim',{'army_id':str(field),'reward_id':str(reward),'amount':999999}).status_code == 422
        key = uuid4()
        mid = claim(operator,world,field,reward,key)
        assert claim(operator,world,field,reward,key) == mid
        with sessions() as db:
            mission = db.get(Mission,mid)
            plan = decode(mission)
            arrival = mission.started_us+sum(plan.durations_us[:plan.turn_index])
            original = copy.deepcopy(db.get(BossReward,reward).original)
        advance_to(world,arrival)
        with sessions() as db:
            mission = db.get(Mission,mid)
            assert mission.kind == 'boss_claim' and mission.status == 'returning' and mission.loot
            assert db.get(BossReward,reward).remaining
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.correlation_id==mid,Ledger.reason=='expedition_loot')) == 0
            for resource,amount in original.items():
                assert amount == db.get(BossReward,reward).remaining.get(resource,0)+mission.loot.get(resource,0)
            carried = mission.loot.copy()
        complete(world,mid)
        with sessions() as db:
            mission = db.get(Mission,mid)
            assert mission.delivered == {r:a*Q for r,a in carried.items()}
            assert db.get(Camp,boss).phase == 'ruins' and db.get(BossReward,reward).remaining
        assert operator.get(f'/api/v1/worlds/{world}/npc/boss-rewards?limit=51').status_code == 422
        advance_to(world,mine[0]['expires_us'])
        with sessions() as db:
            assert db.get(Camp,boss).generation == 1
            assert db.get(BossReward,reward).generation == 0
        assert operator.get(f'/api/v1/worlds/{world}/npc/boss-rewards').json()[0]['expired']
        assert command(operator,f'/{world}/missions/boss-claim',{'army_id':str(field),'reward_id':str(reward)}).status_code == 409


def test_boss_pickup_crash_rolls_back_entitlement_and_retries_without_duplicate_cargo():
    with player(admin=True) as operator,player(admin=True) as other:
        world,city,field,_ = cooperative_defeat(operator,other)
        reward_id = UUID(operator.get(f'/api/v1/worlds/{world}/npc/boss-rewards').json()[0]['id'])
        mid = claim(operator,world,field,reward_id)
        with sessions() as db:
            mission = db.get(Mission,mid)
            plan = decode(mission)
            arrival = mission.started_us+sum(plan.durations_us[:plan.turn_index])
            before = copy.deepcopy(db.get(BossReward,reward_id).remaining)
        with pytest.raises(RuntimeError,match='Crash after reward pickup'):
            with sessions.begin() as db:
                current = db.get(World,world)
                settle_timeline(db,current,db.get(City,city),world_catalog(db,current),arrival)
                assert db.get(Mission,mid).loot
                raise RuntimeError('Crash after reward pickup')
        with sessions() as db:
            assert db.get(BossReward,reward_id).remaining == before and not db.get(Mission,mid).loot
        complete(world,mid)
        with sessions() as db:
            mission = db.get(Mission,mid)
            for resource,amount in before.items():
                assert amount*Q == db.get(BossReward,reward_id).remaining.get(resource,0)*Q+mission.delivered.get(resource,0)
