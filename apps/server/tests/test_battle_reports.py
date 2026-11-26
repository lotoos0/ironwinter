import copy
import json
import subprocess
import sys
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.admin.models import AdminAudit
from app.cities.models import City, Plot
from app.combat.models import Battle, BattleRound
from app.combat.schemas import SkirmishCommand
from app.combat.service import decoded, skirmish
from app.database import sessions
from app.military.models import Army, UnitLedger, UnitStack
from app.simulation.models import Outbox
from tests.test_city import admin_command, command, player
from tests.test_military import recruit, setup


def prepared(operator):
    world_id, city_id = setup(operator)
    assert recruit(operator, world_id, count=3).status_code == 200
    assert admin_command(operator, f"/worlds/{world_id}/advance", {"seconds": 9000,
        "reason": "Prepare real garrison for battle integration"}).status_code == 200
    with sessions() as db:
        army = db.scalar(select(Army).where(Army.world_id == world_id, Army.kind == "garrison"))
        return world_id, city_id, army.id, army.account_id


def body(source_army, **overrides):
    return {"army_id": str(source_army), "enemy_units": [{"unit": "whiteguard", "count": 100}], "confirm_losses": True,
            "terrain": "frozen_plains", "reason": "Audited real battle regression scenario", "seed": 912, **overrides}


def test_battle_applies_real_losses_once_and_stores_exact_authorized_replay() -> None:
    with player(admin=True) as operator:
        world_id, city_id, army_id, _ = prepared(operator)
        key = uuid4()
        first = admin_command(operator, f"/worlds/{world_id}/skirmish", body(army_id), key)
        assert first.status_code == 200, first.text
        assert admin_command(operator, f"/worlds/{world_id}/skirmish", body(army_id), key).json() == first.json()
        battle_id = UUID(first.json()["result"]["battle_id"])
        report = operator.get(f"/api/v1/worlds/{world_id}/reports/{battle_id}")
        assert report.status_code == 200, report.text
        view = report.json()
        assert view["units_lost"] == 3 and view["population_lost"] == 3
        assert view["effects"]["population_before"] == 100 and view["effects"]["population_after"] == 97
        assert view["seed"] == "912" and view["round_details"]
        assert operator.get(f"/api/v1/worlds/{world_id}/reports/{battle_id}/replay").json()["matches"] is True
        listed = operator.get(f"/api/v1/worlds/{world_id}/reports").json()
        assert len(listed) == 1 and listed[0]["rounds"] == len(view["round_details"])
        with sessions() as db:
            city = db.get(City, city_id)
            assert city.population == 97 and city.workforce == 58
            assert db.scalar(select(func.sum(UnitStack.count)).where(UnitStack.world_id == world_id)) == 0
            assert db.scalar(select(func.sum(UnitLedger.delta)).where(UnitLedger.world_id == world_id)) == 0
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id == world_id)) == 1
            assert db.scalar(select(func.count()).select_from(AdminAudit).where(
                AdminAudit.world_id == world_id, AdminAudit.action == "development_skirmish")) == 1
            assert db.scalar(select(func.count()).select_from(Outbox).where(
                Outbox.world_id == world_id, Outbox.kind == "battle_completed")) == 1


def test_reports_and_replays_reject_other_owners_worlds_and_non_admin_scenarios() -> None:
    with player(admin=True) as operator, player(admin=True) as other, player() as ordinary:
        world_id, _, army_id, _ = prepared(operator)
        created = admin_command(operator, f"/worlds/{world_id}/skirmish", body(army_id))
        assert created.status_code == 200, created.text
        battle_id = created.json()["result"]["battle_id"]
        assert command(other, f"/{world_id}/join", {"city_name": "Unrelated City", "faction": "foundry"}).status_code == 200
        assert other.get(f"/api/v1/worlds/{world_id}/reports").json() == []
        for suffix in ("", "/replay"):
            assert other.get(f"/api/v1/worlds/{world_id}/reports/{battle_id}{suffix}").status_code == 404
        assert ordinary.get(f"/api/v1/worlds/{world_id}/reports/{battle_id}").status_code == 404
        assert admin_command(ordinary, f"/worlds/{world_id}/skirmish", body(army_id)).status_code == 403
        public = admin_command(operator, "/worlds", {"name": "Production Battle Protection", "mode": "public",
            "ruleset": "military-1", "reason": "Development combat must reject production worlds"}).json()["world_id"]
        assert admin_command(operator, f"/worlds/{public}/skirmish", body(army_id)).status_code == 403
        assert operator.get(f"/api/v1/worlds/{public}/reports/{battle_id}").status_code == 404


def test_failure_after_casualties_rolls_back_then_new_process_retries_same_seed_once() -> None:
    with player(admin=True) as operator:
        world_id, city_id, army_id, actor_id = prepared(operator)
        key, payload = uuid4(), body(army_id)
        with pytest.raises(RuntimeError, match="Simulated crash"):
            with sessions.begin() as db:
                result = skirmish(db, actor_id, world_id, key, SkirmishCommand.model_validate(payload))
                battle_id = UUID(result.result["battle_id"])
                record = db.get(Battle, battle_id)
                expected_hash = record.result_hash
                assert db.get(City, city_id).population == 97
                raise RuntimeError("Simulated crash after battle effects before commit")
        with sessions() as db:
            assert db.get(City, city_id).population == 100
            assert db.get(Battle, battle_id) is None
            assert db.get(UnitStack, (world_id, army_id, "frost_riflemen")).count == 3
        code = ("import json; from uuid import UUID; from app.database import sessions; "
            "from app.combat.service import skirmish; from app.combat.schemas import SkirmishCommand; "
            "db=sessions(); skirmish(db,UUID('" + str(actor_id) + "'),UUID('" + str(world_id) + "'),UUID('" + str(key)
            + "'),SkirmishCommand.model_validate(json.loads(" + repr(json.dumps(payload)) + "))); db.commit(); db.close()")
        for _ in range(2):
            subprocess.run([sys.executable, "-c", code], check=True, capture_output=True, text=True)
        with sessions() as db:
            assert db.get(Battle, battle_id).result_hash == expected_hash
            assert db.get(City, city_id).population == 97
            assert db.scalar(select(func.count()).select_from(UnitLedger).where(
                UnitLedger.world_id == world_id, UnitLedger.reason == "battle_casualties")) == 1


def test_fractional_defense_damage_persists_across_battles_and_repairs_clear_it() -> None:
    with player(admin=True) as operator:
        world_id, city_id, army_id, _ = prepared(operator)
        built = command(operator, f"/{world_id}/city/construction", {"plot": 3, "building": "fortification"})
        assert built.status_code == 200, built.text
        assert admin_command(operator, f"/worlds/{world_id}/advance", {"seconds": 1000,
            "reason": "Finish real city fortification before damage test"}).status_code == 200
        source = body(army_id, source_side="defender", include_city_defenses=True,
                      enemy_units=[{"unit": "frost_riflemen", "count": 1}])
        # Keep only the wall in this scenario so a tiny siege attack reaches it.
        assert command(operator, f"/{world_id}/armies/demobilize", {
            "army_id": str(army_id), "unit": "frost_riflemen", "count": 3}).status_code == 200
        fractions = []
        for _ in range(2):
            reply = admin_command(operator, f"/worlds/{world_id}/skirmish", source)
            assert reply.status_code == 200, reply.text
            with sessions() as db:
                plot = db.get(Plot, (world_id, city_id, 3))
                fractions.append(plot.condition * 1000000000 - plot.combat_residual)
        assert fractions[1] < fractions[0] < 1000 * 1000000000
        with sessions() as db:
            condition = db.get(Plot, (world_id, city_id, 3)).condition
            assert condition < 1000
        repaired = command(operator, f"/{world_id}/city/repair", {"plot": 3, "expected_condition": condition})
        assert repaired.status_code == 200, repaired.text
        assert admin_command(operator, f"/worlds/{world_id}/advance", {"seconds": 1000,
            "reason": "Complete fractional defense damage repair"}).status_code == 200
        with sessions() as db:
            plot = db.get(Plot, (world_id, city_id, 3))
            assert plot.condition == 1000 and plot.combat_residual == 0


def test_snapshot_and_round_integrity_detect_corruption_without_changing_gameplay() -> None:
    with player(admin=True) as operator:
        world_id, _, army_id, _ = prepared(operator)
        reply = admin_command(operator, f"/worlds/{world_id}/skirmish", body(army_id))
        battle_id = UUID(reply.json()["result"]["battle_id"])
        with sessions() as db:
            record = db.get(Battle, battle_id)
            before = copy.deepcopy(record.snapshot)
            record.snapshot = {**before, "seed": 123}
            with pytest.raises(RuntimeError, match="snapshot integrity"):
                decoded(db, record)
            db.rollback()
        with sessions() as db:
            record = db.get(Battle, battle_id)
            row = db.scalar(select(BattleRound).where(BattleRound.battle_id == battle_id))
            row.payload = {**row.payload, "attacker_morale": 9999}
            db.flush()
            with pytest.raises(RuntimeError, match="result integrity"):
                decoded(db, record)
            db.rollback()
        assert operator.get(f"/api/v1/worlds/{world_id}/reports/{battle_id}/replay").json()["matches"] is True


def test_invalid_scenarios_cannot_insert_battles_or_affect_another_army() -> None:
    with player(admin=True) as operator:
        world_id, city_id, army_id, _ = prepared(operator)
        for overrides, status in (({"enemy_units": [{"unit": "unknown", "count": 1}]}, 422),
                                  ({"enemy_units": [{"unit": "whiteguard", "count": True}]}, 422),
                                  ({"seed": -1}, 422), ({"army_id": str(uuid4())}, 404),
                                  ({"confirm_losses": False}, 422),
                                  ({"include_city_defenses": True}, 422)):
            response = admin_command(operator, f"/worlds/{world_id}/skirmish", body(army_id, **overrides))
            assert response.status_code == status, response.text
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id == world_id)) == 0
            assert db.get(City, city_id).population == 100


def test_battle_rounds_reject_cross_world_references() -> None:
    with player(admin=True) as operator:
        world_id, _, army_id, _ = prepared(operator)
        response = admin_command(operator, f"/worlds/{world_id}/skirmish", body(army_id))
        battle_id = UUID(response.json()["result"]["battle_id"])
        other_world, _ = setup(operator)
        with pytest.raises(IntegrityError):
            with sessions.begin() as db:
                db.add(BattleRound(world_id=other_world, battle_id=battle_id, sequence=0, payload={}))
