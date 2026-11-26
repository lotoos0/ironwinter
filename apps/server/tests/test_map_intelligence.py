from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

from sqlalchemy import func, select

from app.cities.models import City
from app.database import sessions
from app.exploration.geography import circle, region
from app.exploration.models import CityPosition, Observation
from app.exploration.service import observe
from app.worlds.models import World
from tests.test_city import admin_command, command, player


def created(operator):
    response = admin_command(operator, "/worlds", {"name": "Exploration Test", "ruleset": "exploration-1",
        "mode": "public", "reason": "Private map intelligence regression"})
    assert response.status_code == 201, response.text
    return UUID(response.json()["world_id"])


def join(client, world_id, name):
    response = command(client, f"/{world_id}/join", {"city_name": name, "faction": "foundry"})
    assert response.status_code == 200, response.text
    return UUID(response.json()["result"]["city_id"])


def test_transactional_placement_preserves_regions_and_unknown_tiles_leak_nothing() -> None:
    with player(admin=True) as operator, player() as first, player() as second, player() as stranger:
        world_id = created(operator)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(join, first, world_id, "First Hearth"), pool.submit(join, second, world_id, "Second Hearth")]
            city_ids = [f.result() for f in futures]
        with sessions() as db:
            positions = [db.get(CityPosition, (world_id, cid)) for cid in city_ids]
            assert positions[0].x != positions[1].x or positions[0].y != positions[1].y
            for city_id, position in zip(city_ids, positions):
                assert db.get(City, city_id).region == region((position.x, position.y))
        reply = first.get(f"/api/v1/worlds/{world_id}/map")
        assert reply.status_code == 200, reply.text
        view = reply.json()
        assert len(view["tiles"]) == 256
        visible = [t for t in view["tiles"] if t["visibility"] == "visible"]
        assert len(visible) == len(circle((view["origin"]["x"], view["origin"]["y"]), 3))
        assert all(t["observed_us"] is not None and t["intel"] is not None for t in visible)
        assert all(t["intel"] is None and t["observed_us"] is None for t in view["tiles"] if t["visibility"] == "unknown")
        assert [t["intel"]["city"]["name"] for t in visible if t["intel"]["city"]] == ["First Hearth"]
        assert "Second Hearth" not in reply.text and "account_id" not in reply.text
        assert stranger.get(f"/api/v1/worlds/{world_id}/map").status_code == 404
        for query in ("width=33", "x=-1", "x=255&width=2", "height=0"):
            assert first.get(f"/api/v1/worlds/{world_id}/map?{query}").status_code == 422
        assert first.get(f"/api/v1/worlds/{world_id}/city").json()["exploration_available"] is True


def test_explored_contacts_remain_historical_and_observations_never_travel_backwards() -> None:
    with player(admin=True) as operator, player() as first, player() as second:
        world_id = created(operator)
        a_id, b_id = join(first, world_id, "Observer"), join(second, world_id, "Before Rename")
        with sessions.begin() as db:
            world = db.get(World, world_id)
            a, b = db.get(CityPosition, (world_id, a_id)), db.get(CityPosition, (world_id, b_id))
            point, account_id = (b.x, b.y), a.account_id
            observe(db, world, account_id, {point}, 100)
            db.get(City, b_id).name = "Hidden New Name"
        result = first.get(f"/api/v1/worlds/{world_id}/map?x={point[0]}&y={point[1]}&width=1&height=1").json()["tiles"][0]
        assert result["visibility"] == "explored" and result["observed_us"] == 100
        assert result["intel"]["city"]["name"] == "Before Rename"
        with sessions.begin() as db:
            observe(db, db.get(World, world_id), account_id, {point}, 99)
        result = first.get(f"/api/v1/worlds/{world_id}/map?x={point[0]}&y={point[1]}&width=1&height=1").json()["tiles"][0]
        assert result["observed_us"] == 100 and result["intel"]["city"]["name"] == "Before Rename"
        # GETs are projections and do not create history, even in the same world.
        with sessions() as db:
            count = db.scalar(select(func.count()).select_from(Observation).where(Observation.world_id == world_id))
        second.get(f"/api/v1/worlds/{world_id}/map?x={point[0]}&y={point[1]}&width=1&height=1")
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(Observation).where(Observation.world_id == world_id)) == count
        other_world = created(operator)
        join(first, other_world, "Other World")
        other = first.get(f"/api/v1/worlds/{other_world}/map?x={point[0]}&y={point[1]}&width=1&height=1")
        assert "Before Rename" not in other.text and "Hidden New Name" not in other.text
