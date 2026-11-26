import copy
import subprocess
import sys
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.cities.models import Ledger
from app.combat.models import Battle
from app.database import sessions
from app.economy.engine import FACTOR, INVENTORY_DENOMINATOR as Q
from app.economy.kernel import settle_timeline
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.military.models import Army
from app.npc.models import Camp
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from app.cities.models import City
from tests.test_city import command, player
from tests.test_expeditions import advance_to, attack, discovered
from tests.test_scout_missions import prepared, send


def recall(client, world, mission, key=None, body=None):
    return command(client, f'/{world}/missions/{mission}/recall', body or {}, key)


def test_recall_finishes_inflight_leg_then_returns_with_exact_refund_and_persisted_original_plan():
    with player(admin=True) as operator:
        world, _, army, _, body = prepared(operator)
        mid = send(operator, world, body)
        with sessions() as db:
            mission = db.get(Mission, mid)
            original = copy.deepcopy(mission.plan)
            original_hash = mission.plan_hash
            first_due = mission.due_us
            started = mission.started_us
            original_cost = decode(mission).costs
        key = uuid4()
        assert recall(operator, world, mid, key).status_code == 200
        assert recall(operator, world, mid, key).status_code == 200
        with sessions() as db:
            mission = db.get(Mission, mid)
            assert mission.step == 0 and mission.due_us == first_due
            assert mission.recall_requested_us is not None and mission.recalled_us is None
            assert mission.plan == original and not mission.return_plan
            assert db.get(Army, army).status == 'deployed'
        advance_to(world, first_due)
        with sessions() as db:
            mission = db.get(Mission, mid)
            returning = decode(mission)
            assert mission.plan == original and mission.plan_hash == original_hash
            assert mission.recalled_us == first_due and mission.status == 'returning'
            assert returning.points[0] == tuple(original['points'][1])
            assert returning.points[-1] == tuple(original['points'][0])
            assert len(returning.points) == 2 and mission.step == 0
            assert mission.outcome == 'recalled'
            end = first_due + returning.duration_us
            food_rate = returning.food_per_hour
        view = operator.get(f'/api/v1/worlds/{world}/missions').json()[0]
        assert view['reserved_milli'] == original_cost
        assert view['target'] == {'x':body['x'],'y':body['y']}
        assert recall(operator, world, mid).status_code == 409
        with sessions.begin() as db:
            db.get(WorldClock,world).game_us = end
        subprocess.run([sys.executable,'-c',f'from uuid import UUID; from app.worker import process_world; process_world(UUID("{world}"))'],check=True,timeout=30)
        with sessions() as db:
            mission = db.get(Mission,mid)
            assert mission.status == 'completed' and mission.outcome == 'recalled'
            assert mission.returned['food'] == original_cost['food']*Q-food_rate*(end-started)*FACTOR
            assert db.get(Army,army).status == 'stationed'
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.correlation_id==mid,Ledger.reason=='mission_supply_return')) == 1


def test_expedition_recall_before_target_prevents_battle_and_rewards():
    with player(admin=True) as operator:
        world, _, army, camp = discovered(operator)
        mid = attack(operator,world,army,camp)
        with sessions() as db:
            mission = db.get(Mission,mid)
            original_end = mission.started_us+decode(mission).duration_us
            generation = db.get(Camp,camp).generation
        assert recall(operator,world,mid).status_code == 200
        advance_to(world,original_end)
        with sessions() as db:
            mission = db.get(Mission,mid)
            assert mission.status == 'completed' and mission.outcome == 'recalled'
            assert mission.battle_id is None and not mission.delivered and not mission.loot
            assert db.get(Camp,camp).phase == 'active' and db.get(Camp,camp).generation == generation
            assert db.scalar(select(func.count()).select_from(Battle).where(Battle.world_id==world)) == 0


def test_recall_is_private_and_validated_and_rejected_after_arrival():
    with player(admin=True) as operator, player(admin=True) as other:
        world, _, army, camp = discovered(operator)
        mid = attack(operator,world,army,camp)
        assert command(other,f'/{world}/join',{'city_name':'Unrelated recall observer','faction':'foundry'}).status_code == 200
        assert recall(other,world,mid).status_code == 404
        assert recall(operator,world,uuid4()).status_code == 404
        assert recall(operator,world,mid,body={'expected_revision':-1}).status_code == 422
        assert recall(operator,world,mid,body={'expected_revision':999999}).status_code == 409
        assert recall(operator,world,mid,body={'teleport':True}).status_code == 422
        with sessions() as db:
            mission = db.get(Mission,mid)
            plan = decode(mission)
            arrival = mission.started_us+sum(plan.durations_us[:plan.turn_index])
        advance_to(world,arrival)
        assert recall(operator,world,mid).status_code == 409
        with sessions() as db:
            mission = db.get(Mission,mid)
            assert mission.battle_id is not None and mission.recall_requested_us is None


def test_crash_after_turn_before_commit_retries_without_duplicating_supply_consumption():
    with player(admin=True) as operator:
        world, city_id, _, _, body = prepared(operator)
        mid = send(operator,world,body)
        assert recall(operator,world,mid).status_code == 200
        with sessions() as db:
            mission = db.get(Mission,mid)
            first_due = mission.due_us
            supplies = mission.supplies.copy()
        with pytest.raises(RuntimeError,match='Crash after turn'):
            with sessions.begin() as db:
                current = db.get(World,world)
                settle_timeline(db,current,db.get(City,city_id),world_catalog(db,current),first_due)
                assert db.get(Mission,mid).return_plan
                raise RuntimeError('Crash after turn')
        with sessions() as db:
            mission = db.get(Mission,mid)
            assert not mission.return_plan and mission.recalled_us is None and mission.supplies == supplies
        advance_to(world,first_due)
        with sessions() as db:
            mission = db.get(Mission,mid)
            assert mission.recalled_us == first_due and mission.step == 0
            assert mission.supplies['food'] < supplies['food']
            preserved = mission.supplies.copy()
        advance_to(world,first_due)
        with sessions() as db:
            assert db.get(Mission,mid).supplies == preserved
