from uuid import UUID

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from app.cities.models import City
from app.combat.engine import Stack
from app.content import Catalog, catalog_id, load_catalog
from app.database import sessions
from app.economy.kernel import project_timeline, settle_timeline
from app.exploration.geography import region, spawn_slots
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.npc.engine import force, grow, loot, sites
from app.npc.models import Camp
from app.npc.timeline import next_event
from app.simulation.models import Outbox
from app.weather.engine import HOUR_US
from app.worlds.models import Membership, World, WorldClock
from app.worlds.service import world_catalog
from app.worker import process_world, world_batch
from tests.test_city import admin_command, command, player
from tests.test_military import recruit
from tests.test_scout_missions import prepared, send


def test_npc_geography_growth_wounds_and_rewards_are_bounded_and_deterministic() -> None:
    catalog=load_catalog("frontier-1")
    assert catalog.npc
    for seed in (0,91,2**63-1):
        generated=sites(seed)
        points={s.point for s in generated}
        assert len(generated)==len(points)==705 and generated==sites(seed)
        assert all(0<=c<256 for point in points for c in point)
        assert {s.point for s in generated if s.kind=="raider_camp"}=={(x+4,y+4) for x,y in spawn_slots(seed)}
        assert len({region(s.point) for s in generated if s.kind=="abandoned_depot"})==64
        assert all(min((x-a)**2+(y-b)**2 for a,b in spawn_slots(seed))>=32 for x,y in points)
    definition=catalog.npc.camps["raider_camp"]
    current=(Stack("npc:frost_riflemen","frost_riflemen",1,500),)
    for stage in range(1,definition.maximum_stage):
        current,next_stage=grow(definition,current,stage)
        assert next_stage==stage+1 and current[0].wound_milli==500 and current[0].count==stage+1
    assert grow(definition,current,definition.maximum_stage)==(current,definition.maximum_stage)
    assert force(definition)[0].wound_milli==0
    for generation in range(30):
        rewards=loot(91,(12,12),generation,2,definition)
        assert rewards==loot(91,(12,12),generation,2,definition)
        assert all(amount*1000*2*800//1000<=rewards[r]<=amount*1000*2*1200//1000 for r,amount in definition.loot.items())
    invalid=catalog.model_dump(exclude_unset=True)
    invalid["npc"]["camps"]["raider_camp"]["units"]={"unknown":1}
    with pytest.raises(ValidationError):
        Catalog.model_validate(invalid)
    for version in ("foundation-1","survival-1","military-1","exploration-1"):
        legacy=load_catalog(version)
        assert legacy.npc is None and "npc" not in legacy.model_dump(exclude_unset=True)
        assert catalog_id(legacy)==catalog_id(Catalog.model_validate(legacy.model_dump(exclude_unset=True)))


def test_worker_grows_an_empty_world_without_human_input_and_never_repeats_events() -> None:
    with player(admin=True) as operator:
        result=admin_command(operator,"/worlds",{"name":"Independent NPC World","mode":"development","ruleset":"frontier-1",
            "reason":"NPCs must run without human players"})
        assert result.status_code==201,result.text
        world_id=UUID(result.json()["world_id"])
        with sessions.begin() as db:
            clock=db.get(WorldClock,world_id)
            clock.paused=True
            clock.game_us=6*HOUR_US
            assert db.scalar(select(func.count()).select_from(Camp).where(Camp.world_id==world_id))==705
            assert db.scalar(select(func.count()).select_from(Membership).where(Membership.world_id==world_id))==0
            assert world_batch(db,UUID(int=world_id.int-1))[0]==world_id
        for _ in range(6):
            process_world(world_id)
        with sessions() as db:
            raiders=list(db.scalars(select(Camp).where(Camp.world_id==world_id,Camp.kind=="raider_camp")))
            assert len(raiders)==625 and all(c.stage==2 and c.units[0]["count"]==2 and c.changed_us==6*HOUR_US for c in raiders)
            revision=db.get(WorldClock,world_id).revision
            assert db.scalar(select(func.count()).select_from(Outbox).where(Outbox.world_id==world_id))==0
        process_world(world_id)
        with sessions() as db:
            assert db.get(WorldClock,world_id).revision==revision


def test_scout_observes_event_time_npcs_and_explored_snapshots_do_not_update_invisibly() -> None:
    with player(admin=True) as operator:
        world_id,city_id,_,_,body=prepared(operator,ruleset="frontier-1")
        with sessions() as db:
            position=db.get(CityPosition,(world_id,city_id))
            point=(position.x+4,position.y+4)
        body={**body,"x":point[0],"y":point[1]}
        hidden=operator.get(f"/api/v1/worlds/{world_id}/map",params={"x":point[0],"y":point[1],"width":1,"height":1}).json()["tiles"][0]
        assert hidden["intel"] is None
        mission_id=send(operator,world_id,body)
        with sessions.begin() as db:
            mission=db.get(Mission,mission_id)
            end=mission.started_us+decode(mission).duration_us
            assert end<6*HOUR_US
            db.get(WorldClock,world_id).game_us=end
        process_world(world_id)
        params={"x":point[0],"y":point[1],"width":1,"height":1}
        before=operator.get(f"/api/v1/worlds/{world_id}/map",params=params).json()["tiles"][0]
        assert before["visibility"]=="explored" and before["intel"]["camp"]["stage"]==1
        with sessions.begin() as db:
            db.get(WorldClock,world_id).game_us=6*HOUR_US
            world=db.get(World,world_id)
            state,_,trace=project_timeline(db,world,db.get(City,city_id),world_catalog(db,world),6*HOUR_US+1)
            assert state.time_us==6*HOUR_US and trace.pending_events
        backlog=operator.get(f"/api/v1/worlds/{world_id}/map",params=params).json()
        assert backlog["catching_up"] and backlog["tiles"][0]["intel"]["camp"]["stage"]==1
        for _ in range(6):
            process_world(world_id)
        stale=operator.get(f"/api/v1/worlds/{world_id}/map",params=params).json()["tiles"][0]
        assert stale==before
        second=send(operator,world_id,body)
        with sessions.begin() as db:
            mission=db.get(Mission,second)
            db.get(WorldClock,world_id).game_us=mission.started_us+decode(mission).duration_us
        process_world(world_id)
        after=operator.get(f"/api/v1/worlds/{world_id}/map",params=params).json()["tiles"][0]
        assert after["intel"]["camp"]["stage"]==2 and after["observed_us"]>before["observed_us"]


def test_global_events_precede_city_advancement_and_camp_growth_wins_equal_time_ties() -> None:
    with player(admin=True) as operator,player(admin=True) as other:
        world_id,city_id,_,_,body=prepared(operator,ruleset="frontier-1")
        joined=command(other,f"/{world_id}/join",{"city_name":"Other Queue Hearth","faction":"foundry"})
        assert joined.status_code==200,joined.text
        other_id=UUID(joined.json()["result"]["city_id"])
        assert command(other,f"/{world_id}/city/construction",{"plot":2,"building":"barracks"}).status_code==200
        assert admin_command(operator,f"/worlds/{world_id}/advance",{"seconds":600,"reason":"Finish second queue city facility"}).status_code==200
        assert recruit(other,world_id,count=1).status_code==200
        assert admin_command(operator,f"/worlds/{world_id}/advance",{"seconds":9000,"reason":"Finish second queue city training"}).status_code==200
        created=command(other,f"/{world_id}/armies",{"name":"Other Survey"})
        army_id=created.json()["result"]["army_id"]
        from app.military.models import Army
        with sessions() as db:
            garrison=db.scalar(select(Army).where(Army.world_id==world_id,Army.city_id==other_id,Army.kind=="garrison"))
            source=str(garrison.id)
            position=db.get(CityPosition,(world_id,other_id))
            other_body={"army_id":army_id,"x":position.x+1,"y":position.y}
        assert command(other,f"/{world_id}/armies/transfer",{"source_id":source,"target_id":army_id,"unit":"frost_riflemen","count":1}).status_code==200
        assert command(other,f"/{world_id}/city/survival",{"setting":1,"automation":True,"reserve_hours":1,
            "priorities":["heating","food","construction","extraction","industry","civic"]}).status_code==200
        first_id=send(operator,world_id,{**body,"x":body["x"]-4})
        second_id=send(other,world_id,other_body)
        with sessions.begin() as db:
            missions=[db.get(Mission,mid) for mid in (first_id,second_id)]
            earliest=min(missions,key=lambda m:(m.due_us,m.id))
            latest=max(missions,key=lambda m:(m.due_us,m.id))
            target_us,latest_due=earliest.due_us,latest.due_us
            camp=db.scalar(select(Camp).where(Camp.world_id==world_id).order_by(Camp.id).limit(1))
            camp.next_us=earliest.due_us
            world=db.get(World,world_id)
            assert next_event(db,world).entity.id==camp.id
            before=db.get(WorldClock,world_id).revision
            state,trace=settle_timeline(db,world,db.get(City,latest.city_id),world_catalog(db,world),target_us)
            assert not trace.pending_events and state.time_us==target_us
            assert earliest.step==1 and camp.stage==2 and camp.changed_us==earliest.settled_us
            notification=db.scalar(select(Outbox).where(Outbox.world_id==world_id,Outbox.kind.in_(["scout_observed","scout_arrived"]),
                Outbox.payload["entity_id"].astext==str(earliest.id)))
            assert notification.revision>=before+2
            if target_us!=latest_due:
                assert latest.step==0
