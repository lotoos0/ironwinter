"""Physical stationary handover timing on an existing immutable patrol window."""
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.combat.engine import Stack
from app.content import Catalog
from app.diplomacy.patrol_models import InterceptionPatrol
from app.diplomacy.reinforcement_models import ReinforcementStation
from app.exploration.mission_queue import dispatch_plan
from app.exploration.missions import Mission
from app.exploration.travel import plan_return
from app.logistics.supply_models import SupplyDelivery
from app.military.models import UnitStack
from app.worlds.models import World


def active_window(db: Session, world: World, catalog: Catalog, target: Mission) -> InterceptionPatrol | None:
    if target.kind != 'intercept' or target.return_plan:
        return None
    from app.diplomacy.patrols import owned, waiting
    plan = dispatch_plan(target)
    if not waiting(target, plan):
        return None
    _, patrol = owned(db, world, catalog, target)
    if patrol.arrived_us is None or patrol.expires_us is None or patrol.closed_us is not None:
        raise RuntimeError('Invalid stationary supply recipient window')
    return patrol


def next_wake(db: Session, world: World, target: Mission, patrol: InterceptionPatrol) -> int:
    assert patrol.expires_us is not None
    meeting = db.scalar(select(func.min(SupplyDelivery.meeting_us)).join(Mission,
        (Mission.world_id == SupplyDelivery.world_id) & (Mission.id == SupplyDelivery.mission_id)).where(
        SupplyDelivery.world_id == world.id, SupplyDelivery.recipient_id == target.id,
        SupplyDelivery.recipient_phase == 'patrol', SupplyDelivery.outcome == 'pending',
        SupplyDelivery.patrol_arrived_us == patrol.arrived_us, SupplyDelivery.patrol_expires_us == patrol.expires_us,
        SupplyDelivery.meeting_us > target.settled_us, SupplyDelivery.meeting_us < patrol.expires_us,
        Mission.status == 'outbound', Mission.recall_requested_us.is_(None)))
    return min(patrol.expires_us, meeting) if meeting is not None else patrol.expires_us


def remaining_us(db: Session, world: World, catalog: Catalog, target: Mission,
                 patrol: InterceptionPatrol | ReinforcementStation, at: int, *, slow: bool) -> int:
    """Current hold plus nominal actual-expiry return, not a fictional next tile.

    Later combat/track damage can still require real delays and more provisions,
    as with ordinary moving rendezvous. This estimate never grants any stocks.
    """
    assert patrol.expires_us is not None and catalog.exploration is not None and catalog.military is not None
    original = dispatch_plan(target)
    stacks = tuple(Stack(s.unit, s.unit, s.count, s.wound_milli) for s in db.scalars(select(UnitStack).where(
        UnitStack.world_id == world.id, UnitStack.army_id == target.army_id, UnitStack.count > 0).order_by(UnitStack.unit)))
    returning = plan_return(world.seed, catalog.exploration, catalog.military, stacks,
        original.points[target.step], original.points[0], patrol.expires_us, modifiers=original.modifiers,
        rail_path=tuple(reversed(original.points[:target.step+1])) if original.algorithm == 'rail-travel-1' else None)
    return max(0, patrol.expires_us-at)+returning.duration_us*(2 if slow else 1)
