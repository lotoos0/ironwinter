"""Physical escort presence and individual field defense eligibility."""
from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.content import Catalog
from app.diplomacy.escort_models import EscortOrder
from app.diplomacy.escort_permissions import permitted
from app.diplomacy.escort_travel import EscortPlan
from app.diplomacy.hostility import authorize
from app.diplomacy.protection import party
from app.diplomacy.relations import latest, state
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.military.models import Army, UnitStack
from app.worlds.models import World


def provider_cities(world: World, convoy_id: UUID, point: tuple[int, int], at_us: int) -> Select[tuple[UUID]]:
    """Conservative economy barrier. Admission still verifies the plan and latest grant."""
    return select(EscortOrder.city_id).join(Mission, Mission.id == EscortOrder.mission_id).where(
        EscortOrder.world_id == world.id, EscortOrder.convoy_mission_id == convoy_id,
        Mission.world_id == world.id, Mission.status != 'completed', Mission.return_plan == {},
        Mission.recall_requested_us.is_(None), Mission.settled_us <= at_us, Mission.due_us > at_us,
        Mission.step >= Mission.plan['turn_index'].as_integer(),
        Mission.step <= Mission.plan['follow_end'].as_integer(),
        Mission.plan['points'][Mission.step] == list(point))


def present(db: Session, world: World, convoy: Mission, at_us: int) -> list[tuple[City, Mission]]:
    """Read settled occupants only, excluding approaches and independent returns."""
    if (convoy.world_id != world.id or convoy.catalog_id != world.catalog_id
            or convoy.status == 'completed' or convoy.recall_requested_us is not None
            or not convoy.settled_us <= at_us < convoy.due_us):
        return []
    point = decode(convoy).points[convoy.step]
    query = (select(EscortOrder, Mission, City)
        .join(Mission, Mission.id == EscortOrder.mission_id)
        .join(City, City.id == EscortOrder.city_id)
        .join(Army, Army.id == EscortOrder.army_id)
        .where(EscortOrder.world_id == world.id, EscortOrder.convoy_mission_id == convoy.id,
               Mission.status != 'completed', Mission.recall_requested_us.is_(None),
               Mission.settled_us <= at_us, Mission.due_us > at_us, Army.status == 'deployed',
               select(UnitStack.unit).where(UnitStack.world_id == world.id,
                   UnitStack.army_id == Army.id, UnitStack.count > 0).exists())
        .order_by(EscortOrder.issued_us, EscortOrder.mission_id))
    result = []
    for order, trip, city in db.execute(query):
        plan = decode(trip)
        if (not isinstance(plan, EscortPlan) or not plan.turn_index <= trip.step <= plan.follow_end
                or plan.points[trip.step] != point):
            continue
        grant = permitted(db, world, convoy, city)
        if grant is not None and grant.id == order.permission_id:
            result.append((city, trip))
    return result


def defenders(db: Session, world: World, catalog: Catalog, attacker: City,
              convoy: Mission, at_us: int) -> list[tuple[City, Mission]]:
    """Caller has established visibility of the encounter tile."""
    if catalog.escort is None:
        return []
    aggressor = party(db, world, attacker, catalog)
    admitted = []
    for city, trip in present(db, world, convoy, at_us):
        if attacker.account_id == city.account_id:
            continue
        pair = state(attacker.id, city.id, latest(db, world, attacker.id, city.id))
        if authorize(aggressor, party(db, world, city, catalog), pair.relation, at_us,
                     phase='arrival', visible=True).allowed:
            admitted.append((city, trip))
    return admitted
