"""Physical courier timing within the recipient's actual support window."""
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.content import Catalog
from app.diplomacy.reinforcement_models import ReinforcementStation
from app.exploration.mission_queue import dispatch_plan
from app.exploration.missions import Mission
from app.logistics.supply_models import SupplyDelivery
from app.worlds.models import World


def active_window(db: Session, world: World, catalog: Catalog, target: Mission) -> ReinforcementStation | None:
    if target.kind != 'reinforce' or target.return_plan:
        return None
    from app.diplomacy.reinforcements import owned, waiting
    if not waiting(target, dispatch_plan(target)):
        return None
    _, station = owned(db, world, catalog, target)
    if station.arrived_us is None or station.expires_us is None or station.closed_us is not None:
        return None
    return station


def next_wake(db: Session, world: World, target: Mission, station: ReinforcementStation) -> int:
    from app.diplomacy.reinforcements import HOUR_US
    assert station.expires_us is not None
    meeting = db.scalar(select(func.min(SupplyDelivery.meeting_us)).join(Mission,
        (Mission.world_id == SupplyDelivery.world_id) & (Mission.id == SupplyDelivery.mission_id)).where(
        SupplyDelivery.world_id == world.id, SupplyDelivery.recipient_id == target.id,
        SupplyDelivery.recipient_phase == 'reinforcement', SupplyDelivery.outcome == 'pending',
        SupplyDelivery.reinforcement_arrived_us == station.arrived_us,
        SupplyDelivery.reinforcement_expires_us == station.expires_us,
        SupplyDelivery.meeting_us > target.settled_us, SupplyDelivery.meeting_us < station.expires_us,
        Mission.status == 'outbound', Mission.recall_requested_us.is_(None)))
    due = min(station.expires_us, target.settled_us+HOUR_US)
    return min(due, meeting) if meeting is not None else due
