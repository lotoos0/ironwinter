import copy
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.cities.models import City, Ledger
from app.database import sessions
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.economy.kernel import project_timeline, settle_timeline
from app.economy.models import EconomyCheckpoint
from app.economy.persistence import load_state
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition, Observation
from app.military.models import Army, UnitStack
from app.simulation.models import Outbox
from app.simulation.clock import game_time
from datetime import UTC, datetime
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from app.worker import process_world
from tests.test_city import admin_command, command, player
from tests.test_military import recruit, setup


def prepared(operator, *, ruleset="exploration-1", recruits=3, field_units=2, speed=10):
    world_id, city_id = setup(operator,ruleset=ruleset,speed=speed)
    assert recruit(operator,world_id,count=recruits).status_code == 200
    assert admin_command(operator,f"/worlds/{world_id}/advance",{"seconds":9000*max(1,(recruits+5)//6),"reason":"Finish actual scout recruitment"}).status_code == 200
    assert command(operator,f"/{world_id}/city/survival",{"setting":1,"automation":True,"reserve_hours":1,
        "priorities":["heating","food","construction","extraction","industry","civic"]}).status_code == 200
    created = command(operator,f"/{world_id}/armies",{"name":"Survey Group"})
    assert created.status_code == 200,created.text
    army_id = UUID(created.json()["result"]["army_id"])
    with sessions() as db:
        garrison = db.scalar(select(Army).where(Army.world_id==world_id,Army.kind=="garrison"))
        position = db.get(CityPosition,(world_id,city_id))
        body = {"army_id":str(army_id),"x":position.x+5,"y":position.y}
        garrison_id = garrison.id
    moved = command(operator,f"/{world_id}/armies/transfer",{"source_id":str(garrison_id),"target_id":str(army_id),"unit":"frost_riflemen","count":field_units})
    assert moved.status_code == 200,moved.text
    return world_id,city_id,army_id,garrison_id,body


def send(operator,world_id,body,key=None):
    result = command(operator,f"/{world_id}/missions/scout",body,key)
    assert result.status_code == 200,result.text
    return UUID(result.json()["result"]["mission_id"])


def test_real_dispatch_reserves_once_mobilized_people_and_exact_supplies_return() -> None:
    with player(admin=True) as operator:
        world_id,city_id,army_id,garrison_id,body = prepared(operator)
        preview = operator.get(f"/api/v1/worlds/{world_id}/missions/quote",params=body)
        assert preview.status_code == 200,preview.text
        key=uuid4()
        mission_id=send(operator,world_id,body,key)
        assert send(operator,world_id,body,key)==mission_id
        with sessions() as db:
            mission=db.get(Mission,mission_id)
            plan=decode(mission)
            assert mission.supplies == {r:cost*Q for r,cost in plan.costs.items()}
            assert db.get(Army,army_id).status=="deployed"
            city=db.get(City,city_id)
            totals=load_state(db,db.get(World,world_id),city,world_catalog(db,db.get(World,world_id)))
            assert totals.mobilized==3 and totals.military_food_per_hour==300
            assert city.workforce==57 and city.population==100
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.correlation_id==mission_id))==1
            end=mission.started_us+plan.duration_us
        for action in ("transfer","demobilize"):
            data={"source_id":str(army_id),"target_id":str(garrison_id),"unit":"frost_riflemen","count":1} if action=="transfer" else {"army_id":str(army_id),"unit":"frost_riflemen","count":1}
            assert command(operator,f"/{world_id}/armies/{action}",data).status_code==409
        with sessions.begin() as db:
            clock=db.get(WorldClock,world_id)
            clock.game_us=end
        process_world(world_id)
        with sessions() as db:
            mission=db.get(Mission,mission_id)
            assert mission.status=="completed" and mission.step==len(plan.durations_us)
            assert db.get(Army,army_id).status=="stationed"
            assert db.get(UnitStack,(world_id,army_id,"frost_riflemen")).count==2
            assert mission.returned["food"] == plan.costs["food"]*Q-plan.food_per_hour*plan.duration_us*1_000_000_000
            assert db.scalar(select(func.count()).select_from(Outbox).where(Outbox.world_id==world_id,Outbox.kind=="mission_completed"))==1
            checkpoint=copy.deepcopy(db.get(EconomyCheckpoint,(world_id,city_id)).payload)
        process_world(world_id)
        with sessions() as db:
            assert db.get(EconomyCheckpoint,(world_id,city_id)).payload==checkpoint
            assert db.scalar(select(func.count()).select_from(Mission).where(Mission.world_id==world_id))==1
        history=operator.get(f"/api/v1/worlds/{world_id}/missions").json()
        assert history[0]["status"]=="completed" and history[0]["step"]==history[0]["total_steps"]


def test_projection_stops_at_pending_arrival_and_real_worker_adds_timestamped_intelligence() -> None:
    with player(admin=True) as operator:
        world_id,city_id,_,_,body=prepared(operator)
        mission_id=send(operator,world_id,body)
        with sessions.begin() as db:
            mission=db.get(Mission,mission_id)
            plan=decode(mission)
            first_due=mission.due_us
            db.get(WorldClock,world_id).game_us=first_due
            world,city=db.get(World,world_id),db.get(City,city_id)
            before=copy.deepcopy(db.get(EconomyCheckpoint,(world_id,city_id)).payload)
            projected,_,trace=project_timeline(db,world,city,world_catalog(db,world),first_due+100)
            assert projected.time_us==first_due and trace.pending_events
            assert db.get(EconomyCheckpoint,(world_id,city_id)).payload==before
        assert operator.get(f"/api/v1/worlds/{world_id}/city").json()["catching_up"] is True
        projected_mission=operator.get(f"/api/v1/worlds/{world_id}/missions").json()[0]
        assert projected_mission["catching_up"] and projected_mission["step"]==0
        expected_food=(plan.costs["food"]*Q-plan.food_per_hour*plan.durations_us[0]*1_000_000_000)//Q
        assert projected_mission["supplies_milli"]["food"]==expected_food
        with sessions() as db:
            assert db.get(Mission,mission_id).step==0
        process_world(world_id)
        with sessions() as db:
            mission=db.get(Mission,mission_id)
            assert mission.step==1 and mission.settled_us==first_due
            point=plan.points[1]
            observation=db.get(Observation,(world_id,mission.account_id,*point))
            assert observation.observed_us==first_due
        view=operator.get(f"/api/v1/worlds/{world_id}/missions").json()[0]
        assert view["step"]==1 and view["position"]=={"x":point[0],"y":point[1]}


def test_concurrent_commands_cannot_deploy_the_same_army_twice_or_disclose_it() -> None:
    with player(admin=True) as operator,player() as stranger,player(admin=True) as other:
        world_id,city_id,army_id,_,body=prepared(operator)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:command(operator,f"/{world_id}/missions/scout",body),range(2)))
        assert sorted(r.status_code for r in results)==[200,409]
        assert stranger.get(f"/api/v1/worlds/{world_id}/missions").status_code==404
        assert stranger.get(f"/api/v1/worlds/{world_id}/missions/quote",params=body).status_code==404
        assert command(stranger,f"/{world_id}/missions/scout",body).status_code==404
        assert command(other,f"/{world_id}/join",{"city_name":"Unrelated Observer","faction":"foundry"}).status_code==200
        assert other.get(f"/api/v1/worlds/{world_id}/missions").json()==[]
        assert other.get(f"/api/v1/worlds/{world_id}/missions/quote",params=body).status_code==404
        assert command(other,f"/{world_id}/missions/scout",body).status_code==404
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(Mission).where(Mission.world_id==world_id))==1
            assert db.get(City,city_id).workforce==57 and db.get(Army,army_id).status=="deployed"


def test_invalid_dispatch_or_protected_civilian_reserves_leave_army_and_inventory_unchanged() -> None:
    with player(admin=True) as operator:
        world_id,city_id,army_id,garrison_id,body=prepared(operator)
        for change,status in (({"x":True},422),({"x":256},422),({"army_id":str(garrison_id)},409),({"army_id":str(uuid4())},404)):
            assert command(operator,f"/{world_id}/missions/scout",{**body,**change}).status_code==status
        assert command(operator,f"/{world_id}/city/survival",{"setting":1,"automation":True,"reserve_hours":72,
            "priorities":["heating","food","construction","extraction","industry","civic"]}).status_code==200
        with sessions() as db:
            snapshot=copy.deepcopy(db.get(EconomyCheckpoint,(world_id,city_id)).payload)
        rejected=command(operator,f"/{world_id}/missions/scout",body)
        assert rejected.status_code==409 and rejected.json()["detail"]=="mission_insufficient_supplies"
        with sessions() as db:
            assert db.get(Army,army_id).status=="stationed"
            assert db.get(EconomyCheckpoint,(world_id,city_id)).payload==snapshot
            assert db.scalar(select(func.count()).select_from(Mission).where(Mission.world_id==world_id))==0


def test_bounded_catchup_and_corrupted_plan_cannot_skip_or_reapply_events() -> None:
    with player(admin=True) as operator:
        world_id,city_id,_,_,body=prepared(operator)
        mission_id=send(operator,world_id,body)
        with sessions.begin() as db:
            mission=db.get(Mission,mission_id)
            plan=decode(mission)
            end=mission.started_us+plan.duration_us
            world=db.get(World,world_id)
            state,trace=settle_timeline(db,world,db.get(City,city_id),world_catalog(db,world),end,max_segments=1)
            assert trace.pending_events and state.time_us<end
            assert 0<mission.step<len(plan.durations_us)
            db.get(WorldClock,world_id).game_us=end
        with sessions() as db:
            mission=db.get(Mission,mission_id)
            mission.plan={**mission.plan,"speed":999}
            with pytest.raises(RuntimeError,match="integrity"):
                decode(mission)
            db.rollback()
        process_world(world_id)
        with sessions() as db:
            assert db.get(Mission,mission_id).status=="completed"


def test_arrival_failure_rolls_back_then_fresh_process_applies_each_step_once() -> None:
    with player(admin=True) as operator:
        world_id,city_id,army_id,_,body=prepared(operator)
        mission_id=send(operator,world_id,body)
        with sessions() as db:
            mission=db.get(Mission,mission_id)
            end=mission.started_us+decode(mission).duration_us
            supplies=copy.deepcopy(mission.supplies)
        with pytest.raises(RuntimeError,match="Crash"):
            with sessions.begin() as db:
                world=db.scalar(select(World).where(World.id==world_id).with_for_update())
                state,_=settle_timeline(db,world,db.get(City,city_id),world_catalog(db,world),end)
                assert state.time_us==end and db.get(Mission,mission_id).status=="completed"
                raise RuntimeError("Crash before arrival transaction commit")
        with sessions.begin() as db:
            mission=db.get(Mission,mission_id)
            assert mission.step==0 and mission.supplies==supplies
            assert db.get(Army,army_id).status=="deployed"
            db.get(WorldClock,world_id).game_us=end
        code="from uuid import UUID; from app.worker import process_world; process_world(UUID('"+str(world_id)+"'))"
        for _ in range(2):
            subprocess.run([sys.executable,"-c",code],check=True,capture_output=True,text=True)
        with sessions() as db:
            assert db.get(Mission,mission_id).status=="completed"
            assert db.scalar(select(func.count()).select_from(Outbox).where(Outbox.world_id==world_id,Outbox.kind=="mission_completed"))==1


@pytest.mark.parametrize("speed",[1,5,10])
def test_ordinary_player_can_scout_on_public_server_without_development_privileges(speed) -> None:
    with player(admin=True) as operator,player() as ordinary:
        created=admin_command(operator,"/worlds",{"name":"Public Scouting","mode":"public","ruleset":"exploration-1","speed":speed,
            "reason":"Ordinary player public scouting regression"})
        world_id=UUID(created.json()["world_id"])
        joined=command(ordinary,f"/{world_id}/join",{"city_name":"Public Survey Hearth","faction":"foundry"})
        assert joined.status_code==200,joined.text
        city_id=UUID(joined.json()["result"]["city_id"])
        built=command(ordinary,f"/{world_id}/city/construction",{"plot":2,"building":"barracks"})
        assert built.status_code==200,built.text
        with sessions.begin() as db:
            clock=db.get(WorldClock,world_id)
            now=datetime.now(UTC)
            clock.game_us,clock.wall_anchor,clock.paused=game_time(clock,now)+600_000_000,now,True
        process_world(world_id)
        assert recruit(ordinary,world_id,count=2).status_code==200
        with sessions.begin() as db:
            db.get(WorldClock,world_id).game_us+=9000_000_000
        process_world(world_id)
        army=command(ordinary,f"/{world_id}/armies",{"name":"Public Survey Group"})
        assert army.status_code==200,army.text
        army_id=army.json()["result"]["army_id"]
        with sessions() as db:
            garrison=db.scalar(select(Army).where(Army.world_id==world_id,Army.kind=="garrison"))
            point=db.get(CityPosition,(world_id,city_id))
            target={"army_id":army_id,"x":point.x+1,"y":point.y}
            source=str(garrison.id)
        transferred=command(ordinary,f"/{world_id}/armies/transfer",{"source_id":source,"target_id":army_id,"unit":"frost_riflemen","count":1})
        assert transferred.status_code==200,transferred.text
        assert command(ordinary,f"/{world_id}/city/survival",{"setting":1,"automation":True,"reserve_hours":1,
            "priorities":["heating","food","construction","extraction","industry","civic"]}).status_code==200
        mission_id=send(ordinary,world_id,target)
        with sessions.begin() as db:
            mission=db.get(Mission,mission_id)
            db.get(WorldClock,world_id).game_us=mission.started_us+decode(mission).duration_us
        process_world(world_id)
        assert ordinary.get(f"/api/v1/worlds/{world_id}/missions").json()[0]["status"]=="completed"
        assert operator.get(f"/api/v1/worlds/{world_id}/missions").status_code==404
