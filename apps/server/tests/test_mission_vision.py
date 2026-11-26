from app.database import sessions
from app.exploration.geography import circle
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition, Observation
from app.military.models import UnitStack
from app.worlds.models import World
from app.worlds.service import world_catalog
from tests.test_city import player
from tests.test_expeditions import advance_to
from tests.test_scout_missions import prepared, send


def test_losing_recon_unit_reduces_live_vision_and_stops_new_long_range_observations():
    with player(admin=True) as operator:
        world, city, army, _, body = prepared(operator)
        # Legal mixed-stack fixture isolates loss of the recon carrier; no public grant API.
        with sessions.begin() as db:
            db.add(UnitStack(world_id=world,army_id=army,unit='scout_balloon',count=1,wound_milli=0))
        mid = send(operator,world,body)
        with sessions() as db:
            mission = db.get(Mission,mid)
            plan = decode(mission)
            assert plan.vision == 4
            third = mission.started_us+sum(plan.durations_us[:3])
        advance_to(world,third)
        with sessions.begin() as db:
            mission = db.get(Mission,mid)
            assert mission.step == 3
            next_point = plan.points[4]
            origin = db.get(CityPosition,(world,city))
            rules = world_catalog(db,db.get(World,world)).exploration
            candidates = circle(next_point,4)-circle(next_point,2)-circle((origin.x,origin.y),rules.city_vision)
            point = sorted(candidates)[0]
            previous = db.get(Observation,(world,mission.account_id,*point))
            before = previous.observed_us if previous else None
            next_due = mission.due_us
            # Combat-casualty fixture; the mission's immutable quoted plan remains intact.
            db.get(UnitStack,(world,army,'scout_balloon')).count = 0
        advance_to(world,next_due)
        view = operator.get(f'/api/v1/worlds/{world}/map',params={'x':point[0],'y':point[1],'width':1,'height':1})
        assert view.status_code == 200,view.text
        tile = view.json()['tiles'][0]
        assert tile['visibility'] != 'visible'
        with sessions() as db:
            mission = db.get(Mission,mid)
            assert decode(mission).vision == 4  # Keep the original dispatched snapshot.
            observation = db.get(Observation,(world,mission.account_id,*point))
            assert (observation.observed_us if observation else None) == before
