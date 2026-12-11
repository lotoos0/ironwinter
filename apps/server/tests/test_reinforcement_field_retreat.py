"""Native field-retreat lifecycle prerequisite; combat admission remains gated.

Initial source/forces/contact/clock are explicit fixtures. Retreat itself is
exercised directly, not presented as a battle or an admitted interception.
"""
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.database import sessions
from app.diplomacy.field_encounter import retreat
from app.diplomacy.reinforcement_models import ReinforcementStation
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import save_stock, stock_state
from app.exploration.missions import Mission
from app.military.models import Army, UnitStack
from app.worlds.models import World
from app.worlds.service import world_catalog
from app.cities.models import City
from tests.test_city import player
from tests.test_city_attacks import at
from tests.test_interception_paid_air import finish
from tests.test_reinforcement_runtime import launched


@pytest.mark.parametrize('stationed', [False, True])
def test_field_retreat_closes_native_support_window_and_physically_returns_without_player_recall(stationed):
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, cid, _, _, _, _, mid, plan, arrival = launched(operator, host, provider)
        if stationed:
            at(wid, arrival)
        # A failure after native closure must roll back both that closure and
        # the physical transition, so the same real order remains retryable.
        with pytest.raises(RuntimeError, match='field-retreat-rollback'):
            with sessions.begin() as db:
                world = db.scalar(select(World).where(World.id == wid).with_for_update())
                mission = db.get(Mission, mid)
                carried = stock_state(mission, decode(mission))
                with patch('app.diplomacy.field_encounter.turn_home',
                           side_effect=RuntimeError('field-retreat-rollback')):
                    retreat(db, world, db.get(City, cid), world_catalog(db, world), mission, carried)
        with sessions() as db:
            assert db.get(ReinforcementStation, (wid, mid)).closed_us is None
            mission = db.get(Mission, mid)
            assert mission.status == 'outbound' and not mission.return_plan
        with sessions.begin() as db:
            world = db.scalar(select(World).where(World.id == wid).with_for_update())
            mission = db.get(Mission, mid)
            station = db.get(ReinforcementStation, (wid, mid))
            original_hash, supplies = mission.plan_hash, dict(mission.supplies)
            boundary = mission.settled_us
            assert (station.arrived_us is not None) == stationed
            carried = stock_state(mission, decode(mission))
            retreat(db, world, db.get(City, cid), world_catalog(db, world), mission, carried)
            save_stock(mission, carried)
            db.flush()
            assert station.closed_us == boundary and station.outcome == 'retreated'
            assert mission.status == 'returning' and mission.recall_requested_us is None
            assert mission.outcome == 'interception_defeat'
            assert mission.plan_hash == original_hash and mission.supplies == supplies
            assert decode(mission).points[-1] == plan.points[0]
        finish(wid, mid)
        with sessions() as db:
            mission = db.get(Mission, mid)
            assert mission.status == 'completed'
            assert db.get(Army, mission.army_id).status == 'stationed'
            assert db.scalar(select(UnitStack.count).where(UnitStack.world_id == wid,
                UnitStack.army_id == mission.army_id, UnitStack.unit == 'frost_riflemen')) == 5
            station = db.get(ReinforcementStation, (wid, mid))
            assert station.closed_us == boundary and station.outcome == 'retreated'
