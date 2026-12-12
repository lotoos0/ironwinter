"""Owned field formations after movement, consumption and attrition settlement."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.combat.coalition import ALGORITHM, CoalitionResult, Formation, simulate
from app.combat.coalition_snapshot import CoalitionSnapshot
from app.combat.engine import Environment, Side, Stack
from app.commanders.combat import attack
from app.content import Catalog
from app.economy.persistence import load_state
from app.exploration.missions import Mission
from app.exploration.provisions import Provisions
from app.military.models import UnitStack
from app.worlds.models import World


def formation(db: Session, world: World, catalog: Catalog, city: City, trip: Mission,
              carried: Provisions, at: int) -> Formation:
    if (city.world_id != world.id or trip.world_id != world.id or trip.city_id != city.id
            or trip.account_id != city.account_id or trip.catalog_id != world.catalog_id
            or trip.status == 'completed' or trip.settled_us != at):
        raise RuntimeError('Invalid field formation ownership or settlement')
    state = load_state(db, world, city, catalog)
    if state.time_us != at:
        raise RuntimeError('Field formation economy is not settled')
    troops = tuple(Stack('unit:'+s.unit, s.unit, s.count, s.wound_milli) for s in db.scalars(
        select(UnitStack).where(UnitStack.world_id == world.id, UnitStack.army_id == trip.army_id,
            UnitStack.count > 0).order_by(UnitStack.unit)))
    supplied = (not carried.food_rate or trip.supplies['food'] > 0) and (
        not carried.fuel_rate or trip.supplies['fuel'] > 0)
    return Formation(trip.army_id, city.id, city.account_id, Side(troops, morale=state.morale,
        supply_permille=1000 if supplied else 250,
        commander_attack_permille=attack(db, world, city, catalog, trip.army_id, at),
        faction=catalog.faction_profile(state.faction).combat()))


def escorted_battle(world: World, catalog: Catalog, seed: int, environment: Environment,
                    attacker: Formation, carrier: Formation,
                    escorts: tuple[Formation, ...]) -> tuple[CoalitionSnapshot, CoalitionResult]:
    if catalog.escort is None or catalog.military is None or not escorts:
        raise ValueError('Escorted battle requires active escort formations')
    snapshot = CoalitionSnapshot(2, ALGORITHM, world.catalog_id, catalog.military, seed,
        environment, (attacker,), (carrier, *escorts), carrier.army_id)
    return snapshot, simulate(snapshot.military, snapshot.attackers, snapshot.defenders, environment, seed)
