import copy
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

from sqlalchemy import func, select

from app.admin.service import AdminCommand
from app.cities.models import City, Ledger, Plot
from app.cities import service as cities
from app.economy.persistence import load_state
from app.database import sessions
from app.economy.activation import activate_survival
from app.economy.models import EconomyCheckpoint, WorkforcePriority
from app.simulation.models import Job, Outbox
from app.worlds.models import World
from app.worker import process_world
from tests.test_city import admin_command, command, player
from tests.test_economy_persistence import setup_development


def setup(operator):
    world_id, city_id, actor_id = setup_development(operator)
    with sessions.begin() as db:
        activate_survival(db, actor_id, world_id, AdminCommand(reason="Survival API acceptance setup"))
    return world_id, city_id


def configuration():
    return {"setting": 1, "automation": True, "reserve_hours": 12,
            "priorities": ["heating", "food", "construction", "extraction", "industry", "civic"]}


def test_construction_replan_matches_authoritative_reload(monkeypatch) -> None:
    original = cities.replan_loaded_city
    checked = []

    def compare(db, world, city, catalog, state):
        assert state == load_state(db, world, city, catalog)
        checked.append(city.id)
        return original(db, world, city, catalog, state)

    with player(admin=True) as operator:
        world_id, city_id = setup(operator)
        monkeypatch.setattr(cities, "replan_loaded_city", compare)
        response = command(operator, f"/{world_id}/city/construction", {"plot": 2, "building": "coal_mine"})
        assert response.status_code == 200, response.text
        assert checked == [city_id]


def test_city_reads_last_commit_while_world_writer_is_busy() -> None:
    with player(admin=True) as operator, ThreadPoolExecutor(max_workers=1) as pool:
        world_id, city_id = setup(operator)
        with sessions() as writer:
            writer.get_one(World, world_id, with_for_update=True)
            city = writer.get_one(City, city_id)
            committed = city.name
            city.name = "Uncommitted rename"
            writer.flush()
            response = pool.submit(operator.get, f"/api/v1/worlds/{world_id}/city").result(timeout=5)
            assert response.status_code == 200, response.text
            assert response.json()["name"] == committed


def test_survival_reads_project_without_writes_and_do_not_disclose_seed() -> None:
    with player(admin=True) as operator:
        world_id, city_id = setup(operator)
        with sessions() as db:
            before = copy.deepcopy(db.get(EconomyCheckpoint, (world_id, city_id)).payload)
            count = db.scalar(select(func.count()).select_from(Ledger).where(Ledger.city_id == city_id))
        for _ in range(3):
            response = operator.get(f"/api/v1/worlds/{world_id}/city")
            assert response.status_code == 200, response.text
            view = response.json()
            assert view["survival"]["simulated_us"] == view["clock"]["game_us"]
            assert len(view["survival"]["forecast"]) == 4
            assert sum(view["survival"]["sector_workers"].values()) <= view["workforce"]
            assert view["survival"]["resources"]["food"]["reserved"] > 0
            assert view["plots"][0]["temperature_centi"] is not None
            assert '"seed"' not in response.text and '"fronts"' not in response.text
            assert list(view["balances"]) == sorted(view["balances"])
        with sessions() as db:
            assert db.get(EconomyCheckpoint, (world_id, city_id)).payload == before
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.city_id == city_id)) == count


def test_configure_survival_is_validated_idempotent_and_world_scoped() -> None:
    with player(admin=True) as operator, player() as stranger:
        world_id, city_id = setup(operator)
        body, key = configuration(), uuid4()
        configured = command(operator, f"/{world_id}/city/survival", body, key)
        assert configured.status_code == 200, configured.text
        assert command(operator, f"/{world_id}/city/survival", body, key).json() == configured.json()
        assert command(operator, f"/{world_id}/city/survival", {**body, "reserve_hours": 24}, key).status_code == 409
        assert command(stranger, f"/{world_id}/city/survival", body).status_code == 404
        assert command(operator, f"/{world_id}/city/survival", {**body, "setting": 5}).status_code == 409
        assert command(operator, f"/{world_id}/city/survival", {**body, "priorities": ["food"] * 6}).status_code == 422
        assert command(operator, f"/{world_id}/city/survival", {**body, "reserve_hours": 73}).status_code == 422
        assert command(operator, f"/{world_id}/city/survival", {**body, "city_id": str(uuid4())}).status_code == 422
        view = operator.get(f"/api/v1/worlds/{world_id}/city").json()
        assert view["survival"]["priorities"] == body["priorities"]
        assert view["survival"]["reserve_hours"] == 12
        with sessions() as db:
            assert list(db.scalars(select(WorkforcePriority.sector).where(
                WorkforcePriority.world_id == world_id, WorkforcePriority.city_id == city_id)
                .order_by(WorkforcePriority.priority))) == body["priorities"]
            assert db.scalar(select(func.count()).select_from(Outbox).where(
                Outbox.world_id == world_id, Outbox.kind == "survival_configured")) == 1


def test_construction_cancel_grant_repair_and_time_advance_use_the_same_economy() -> None:
    with player(admin=True) as operator:
        world_id, city_id = setup(operator)
        built = command(operator, f"/{world_id}/city/construction", {"plot": 4, "building": "coal_mine"})
        assert built.status_code == 200, built.text
        job_id = built.json()["result"]["job_id"]
        view = operator.get(f"/api/v1/worlds/{world_id}/city").json()
        assert next(j for j in view["jobs"] if j["id"] == job_id)["remaining_work_us"] > 0
        cancelled = command(operator, f"/{world_id}/jobs/{job_id}/cancel", {})
        assert cancelled.status_code == 200, cancelled.text
        assert cancelled.json()["result"]["refund"]["steel"] == 112_500
        grant = admin_command(operator, f"/worlds/{world_id}/resources", {
            "city_id": str(city_id), "amounts": {"steel": 1000}, "reason": "Ledgered survival grant regression"})
        assert grant.status_code == 200, grant.text
        with sessions.begin() as db:
            plot = db.get(Plot, (world_id, city_id, 2))
            plot.condition = 500
        key = uuid4()
        assert command(operator, f"/{world_id}/city/repair", {"plot": 2, "expected_condition": 499}).status_code == 409
        repair = command(operator, f"/{world_id}/city/repair", {"plot": 2, "expected_condition": 500}, key)
        assert repair.status_code == 200, repair.text
        assert command(operator, f"/{world_id}/city/repair", {"plot": 2, "expected_condition": 500}, key).json() == repair.json()
        repair_id = UUID(repair.json()["result"]["job_id"])
        advanced = admin_command(operator, f"/worlds/{world_id}/advance", {
            "seconds": 180, "reason": "Complete real transactional repair scenario"})
        assert advanced.status_code == 200, advanced.text
        with sessions() as db:
            assert db.get(Job, repair_id).status == "completed"
            assert db.get(Plot, (world_id, city_id, 2)).condition == 1000
            assert db.get(Plot, (world_id, city_id, 2)).level == 1
            assert db.scalar(select(func.count()).select_from(Ledger).where(
                Ledger.city_id == city_id, Ledger.reason == "repair_reservation", Ledger.resource == "steel")) == 1


def test_joining_activated_world_initializes_checkpoint_without_legacy_upkeep() -> None:
    with player(admin=True) as operator, player(admin=True) as second:
        world_id, _ = setup(operator)
        joined = command(second, f"/{world_id}/join", {"city_name": "Second Survival City", "faction": "iron_rail"})
        assert joined.status_code == 200, joined.text
        city_id = UUID(joined.json()["result"]["city_id"])
        view = second.get(f"/api/v1/worlds/{world_id}/city").json()
        assert view["survival"] is not None and view["population"] == 100
        assert view["survival"]["resources"]["coal"]["total"] >= 4_999_000
        with sessions() as db:
            assert db.get(City, city_id).world_id == world_id
            assert db.get(EconomyCheckpoint, (world_id, city_id)).catalog_id == db.get(World, world_id).catalog_id


def test_activation_http_command_is_audited_idempotent_and_admin_development_only() -> None:
    with player(admin=True) as operator, player() as ordinary:
        world_id, city_id, _ = setup_development(operator)
        body, key = {"reason": "Explicit survival activation through GM API"}, uuid4()
        assert admin_command(ordinary, f"/worlds/{world_id}/survival", body).status_code == 403
        first = admin_command(operator, f"/worlds/{world_id}/survival", body, key)
        assert first.status_code == 200, first.text
        assert admin_command(operator, f"/worlds/{world_id}/survival", body, key).json() == first.json()
        assert admin_command(operator, f"/worlds/{world_id}/survival", body).status_code == 409
        created = admin_command(operator, "/worlds", {
            "name": "Protected Public Foundation", "mode": "public", "reason": "Verify public catalog protection"})
        public_id = created.json()["world_id"]
        assert admin_command(operator, f"/worlds/{public_id}/survival", body).status_code == 403
        with sessions() as db:
            assert db.get(EconomyCheckpoint, (world_id, city_id)) is not None


def test_new_public_world_includes_survival_and_military_and_isolates_two_ordinary_players() -> None:
    with player(admin=True) as operator, player() as first, player() as second:
        created = operator.post('/api/v1/admin/worlds', json={
            "name": "Multiplayer Survival Default", "mode": "public", "speed": 5,
            "reason": "Default survival multiplayer acceptance"}, headers={"Idempotency-Key": str(uuid4())})
        assert created.status_code == 201, created.text
        world_id = UUID(created.json()["world_id"])
        for client, name in ((first, "First Survival Hearth"), (second, "Second Survival Hearth")):
            joined = command(client, f"/{world_id}/join", {"city_name": name, "faction": "foundry"})
            assert joined.status_code == 200, joined.text
            city = client.get(f"/api/v1/worlds/{world_id}/city").json()
            assert city["survival"] is not None and city["world"]["speed"] == 5
            assert city["military_available"] is True
            assert client.get(f"/api/v1/worlds/{world_id}/military").status_code == 200
        first_build = command(first, f"/{world_id}/city/construction", {"plot": 2, "building": "coal_mine"})
        assert first_build.status_code == 200, first_build.text
        a = first.get(f"/api/v1/worlds/{world_id}/city").json()
        b = second.get(f"/api/v1/worlds/{world_id}/city").json()
        assert a["balances"]["steel"] == 2_850_000 and b["balances"]["steel"] == 3_000_000
        assert a["plots"][2]["building"] == "coal_mine" and b["plots"][2]["building"] is None
        assert command(second, f"/{world_id}/jobs/{first_build.json()['result']['job_id']}/cancel", {}).status_code == 404
        process_world(world_id)
        assert admin_command(operator, f"/worlds/{world_id}/advance", {
            "seconds": 86400, "reason": "Production time control must be rejected"}).status_code == 403
