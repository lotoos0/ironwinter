import copy
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.cities.models import City, Ledger
from app.combat.engine import Stack
from app.combat.models import Battle
from app.database import sessions
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.economy.kernel import settle_timeline
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.exploration.provisions import Provisions, consume_carried, fit_cargo
from app.military.models import Army, UnitLedger, UnitStack
from app.npc.models import Camp
from app.npc.service import stacks_adapter
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from app.worker import process_world
from tests.test_city import command, player
from tests.test_scout_missions import prepared, send


def advance_to(world_id,target):
    with sessions.begin() as db:
        db.get(WorldClock,world_id).game_us=target
    for _ in range(20):
        process_world(world_id)


def discovered(operator, *, ruleset="frontier-1"):
    world_id,city_id,army_id,_,body=prepared(operator,ruleset=ruleset,recruits=6,field_units=5)
    with sessions() as db:
        point=db.get(CityPosition,(world_id,city_id))
        camp=db.scalar(select(Camp).where(Camp.world_id==world_id,Camp.x==point.x+4,Camp.y==point.y+4))
        camp_id=camp.id
        target={**body,"x":camp.x,"y":camp.y}
    scout=send(operator,world_id,target)
    with sessions() as db:
        mission=db.get(Mission,scout)
        end=mission.started_us+decode(mission).duration_us
    advance_to(world_id,end)
    return world_id,city_id,army_id,camp_id


def attack(operator,world_id,army_id,camp_id,key=None):
    result=command(operator,f"/{world_id}/missions/expedition",{"army_id":str(army_id),"camp_id":str(camp_id),"confirm_losses":True},key)
    assert result.status_code==200,result.text
    return UUID(result.json()["result"]["mission_id"])


def test_provisions_remain_conserved_when_carrier_loss_forces_abandonment_and_shortage() -> None:
    state=Provisions(300,200,2)
    supplies={"food":Q,"fuel":2*Q}
    kept,goods=fit_cargo(state,supplies,{"steel":10},["steel"])
    assert sum(kept.values())==2*Q and not goods
    assert state.abandoned=={"fuel":Q,"steel":10*Q}
    left=consume_carried(state,kept,3_600_000_000)
    assert left=={"food":0,"fuel":0} and state.slow and state.hungry_us>0
    assert all(v>=0 for v in left.values())


def test_real_arrival_battle_camp_defeat_report_replay_and_physical_loot_delivery_once() -> None:
    with player(admin=True) as operator:
        world_id,city_id,army_id,camp_id=discovered(operator)
        key=uuid4()
        mission_id=attack(operator,world_id,army_id,camp_id,key)
        assert attack(operator,world_id,army_id,camp_id,key)==mission_id
        with sessions() as db:
            mission=db.get(Mission,mission_id)
            plan=decode(mission)
            arrival=mission.started_us+sum(plan.durations_us[:plan.turn_index])
            end=mission.started_us+plan.duration_us
            assert mission.battle_id is None and not mission.loot
        advance_to(world_id,arrival)
        with sessions() as db:
            mission=db.get(Mission,mission_id)
            battle_id=mission.battle_id
            assert battle_id and mission.outcome=="victory" and mission.status=="returning"
            assert mission.loot and not mission.delivered
            assert db.get(Camp,camp_id).phase=="ruins"
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.correlation_id==mission_id,Ledger.reason=="expedition_loot"))==0
            battle=db.get(Battle,battle_id)
            assert battle.kind=="pve" and battle.effects["loot_collected_milli"]==mission.loot
            expected_loot=mission.loot.copy()
        replay=operator.get(f"/api/v1/worlds/{world_id}/reports/{battle_id}/replay")
        assert replay.status_code==200 and replay.json()["matches"]
        advance_to(world_id,end)
        with sessions() as db:
            mission=db.get(Mission,mission_id)
            assert mission.status=="completed" and db.get(Army,army_id).status=="stationed"
            assert mission.delivered=={r:a*Q for r,a in expected_loot.items()}
            assert not mission.loot
            for resource,amount in expected_loot.items():
                assert db.scalar(select(func.sum(Ledger.delta)).where(Ledger.correlation_id==mission_id,
                    Ledger.reason=="expedition_loot",Ledger.resource==resource))==amount
            next_spawn=db.get(Camp,camp_id).next_us
            population=db.get(City,city_id).population
            count=db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id==world_id))
        process_world(world_id)
        with sessions() as db:
            assert db.get(City,city_id).population==population
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id==world_id))==count==1
        advance_to(world_id,next_spawn)
        with sessions() as db:
            camp=db.get(Camp,camp_id)
            assert camp.phase=="active" and camp.generation==1 and camp.stage==1 and camp.loot


def test_unseen_cross_world_and_unconfirmed_targets_are_rejected() -> None:
    with player(admin=True) as operator,player(admin=True) as other:
        world_id,city_id,army_id,_,_=prepared(operator,ruleset="frontier-1")
        with sessions() as db:
            camp=db.scalar(select(Camp).where(Camp.world_id==world_id).limit(1))
            camp_id=camp.id
        body={"army_id":str(army_id),"camp_id":str(camp_id),"confirm_losses":True}
        assert command(operator,f"/{world_id}/missions/expedition",body).status_code==404
        assert command(operator,f"/{world_id}/missions/expedition",{**body,"confirm_losses":False}).status_code==422
        assert command(operator,f"/{world_id}/missions/expedition",{**body,"cost":0}).status_code==422
        assert command(other,f"/{world_id}/join",{"city_name":"Unrelated Camp Scout","faction":"foundry"}).status_code==200
        assert command(other,f"/{world_id}/missions/expedition",body).status_code==404
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id==world_id))==0
            assert db.get(Army,army_id).status=="stationed" and db.get(City,city_id).population==100


def test_annihilation_removes_actual_people_and_never_teleports_loot_or_negative_supplies() -> None:
    with player(admin=True) as operator:
        world_id,city_id,army_id,camp_id=discovered(operator)
        # Adversarial legal NPC stack fixture; no production scenario endpoint.
        with sessions.begin() as db:
            db.get(Camp,camp_id).units=stacks_adapter.dump_python((Stack("npc:whiteguard","whiteguard",1000),),mode="json")
        mission_id=attack(operator,world_id,army_id,camp_id)
        with sessions() as db:
            mission=db.get(Mission,mission_id)
            plan=decode(mission)
            arrival=mission.started_us+sum(plan.durations_us[:plan.turn_index])
        advance_to(world_id,arrival)
        with sessions() as db:
            mission=db.get(Mission,mission_id)
            assert mission.status=="completed" and mission.outcome=="destroyed"
            assert db.get(UnitStack,(world_id,army_id,"frost_riflemen")).count==0
            assert db.get(City,city_id).population==95
            assert not mission.loot and not mission.delivered and all(v==0 for v in mission.supplies.values())
            assert db.scalar(select(func.sum(UnitLedger.delta)).where(UnitLedger.correlation_id==mission.battle_id))==-5


def test_failure_before_battle_commit_rolls_back_all_effects_and_retries_same_report() -> None:
    with player(admin=True) as operator:
        world_id,city_id,_,camp_id=discovered(operator)
        with sessions() as db:
            army=db.scalar(select(Army).where(Army.world_id==world_id,Army.kind=="field"))
            army_id=army.id
        mission_id=attack(operator,world_id,army_id,camp_id)
        with sessions() as db:
            mission=db.get(Mission,mission_id)
            plan=decode(mission)
            arrival=mission.started_us+sum(plan.durations_us[:plan.turn_index])
            camp_units=copy.deepcopy(db.get(Camp,camp_id).units)
        with pytest.raises(RuntimeError,match="Crash"):
            with sessions.begin() as db:
                world=db.get(World,world_id)
                settle_timeline(db,world,db.get(City,city_id),world_catalog(db,world),arrival)
                report_id=db.get(Mission,mission_id).battle_id
                assert report_id
                raise RuntimeError("Crash after effects before commit")
        with sessions() as db:
            assert db.get(Mission,mission_id).battle_id is None
            assert db.get(Camp,camp_id).units==camp_units and db.get(Battle,report_id) is None
        advance_to(world_id,arrival)
        with sessions() as db:
            assert db.get(Mission,mission_id).battle_id==report_id


def test_two_dispatched_armies_cannot_claim_the_same_camp_generation_twice() -> None:
    with player(admin=True) as operator:
        world_id,city_id,army_id,camp_id=discovered(operator)
        created=command(operator,f"/{world_id}/armies",{"name":"Following Expedition"})
        second_army=created.json()["result"]["army_id"]
        with sessions() as db:
            garrison=db.scalar(select(Army).where(Army.world_id==world_id,Army.kind=="garrison"))
            source=str(garrison.id)
        assert command(operator,f"/{world_id}/armies/transfer",{"source_id":source,"target_id":second_army,"unit":"frost_riflemen","count":1}).status_code==200
        first=attack(operator,world_id,army_id,camp_id)
        with sessions.begin() as db:
            db.get(WorldClock,world_id).game_us+=1_000_000
        second=attack(operator,world_id,UUID(second_army),camp_id)
        with sessions() as db:
            missions=[db.get(Mission,mid) for mid in (first,second)]
            end=max(m.started_us+decode(m).duration_us for m in missions)
        advance_to(world_id,end)
        with sessions() as db:
            a,b=db.get(Mission,first),db.get(Mission,second)
            assert a.outcome=="victory" and a.delivered
            assert b.outcome=="target_empty" and b.battle_id is None and not b.delivered
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id==world_id))==1


def test_depleted_carried_food_causes_real_bounded_attrition_without_stalling_the_worker() -> None:
    with player(admin=True) as operator:
        world_id,city_id,army_id,_,body=prepared(operator,ruleset="frontier-1",recruits=6,field_units=5)
        with sessions() as db:
            position=db.get(CityPosition,(world_id,city_id))
            x=position.x+25 if position.x<128 else position.x-25
        scout=send(operator,world_id,{**body,"x":x})
        with sessions.begin() as db:
            mission=db.get(Mission,scout)
            # Adversarial supply-loss fixture; public convoy interception is M6.
            mission.supplies={"food":0,"fuel":0}
            end=mission.started_us+decode(mission).duration_us
        advance_to(world_id,end)
        with sessions() as db:
            mission=db.get(Mission,scout)
            remaining=db.get(UnitStack,(world_id,army_id,"frost_riflemen")).count
            assert mission.status=="completed" and 0<=remaining<5
            assert db.get(City,city_id).population==100-(5-remaining)
            assert db.scalar(select(func.sum(UnitLedger.delta)).where(UnitLedger.correlation_id==scout,UnitLedger.reason=="mission_attrition"))==remaining-5
            assert all(amount>=0 for amount in mission.supplies.values())
