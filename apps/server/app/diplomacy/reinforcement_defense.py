"""Prepare real friendly station formations at a drained defense boundary.

World-event callers own transaction/locks and the eventual battle admission,
effects and recording. This is not authorization to attack a protected/treaty
party. The NPC consumer wraps this frame with native recording/aftermath;
player-versus-player admission and native consumers remain separate gates.
"""
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.combat.coalition import MAX_FORMATIONS, Formation
from app.combat.engine import Side, Stack
from app.commanders.combat import attack as commander_attack
from app.content import Catalog
from app.diplomacy.reinforcement_economy import occupants
from app.diplomacy.reinforcements import owned, settle_wait, waiting
from app.economy.persistence import load_state
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import stock_state
from app.exploration.missions import Mission
from app.military.models import Army, UnitStack
from app.worlds.models import World


@dataclass(frozen=True)
class Defender:
    mission: Mission
    city: City
    army: Army
    formation: Formation


def prepare_defenders(db: Session, world: World, recipient: City, catalog: Catalog, at: int) -> tuple[Defender, ...]:
    if type(at) is not int or at < 0:
        raise ValueError('Invalid reinforcement defense time')
    if recipient.world_id != world.id:
        raise RuntimeError('Cross-world reinforcement defense')
    if catalog.reinforcement is None:
        return ()
    if load_state(db, world, recipient, catalog).time_us != at:
        raise RuntimeError('Reinforcement defense skipped its host economy boundary')
    missions = list(db.scalars(select(Mission).where(Mission.world_id == world.id,
        Mission.id.in_(occupants(world, recipient, at))).order_by(Mission.army_id).limit(MAX_FORMATIONS)))
    # Reserve one formation for the real host, without silently truncating any
    # native deployment if its policy/schema invariants have been broken.
    if len(missions) >= MAX_FORMATIONS:
        raise RuntimeError('Reinforcement defense exceeds native formation bounds')
    # Validate the whole physical/economy frame before consuming any stock.
    for mission in missions:
        order, _ = owned(db, world, catalog, mission)
        provider, army = db.get(City, order.city_id), db.get(Army, order.army_id)
        plan = decode(mission)
        if (provider is None or army is None or (army.world_id, army.city_id, army.account_id,
                army.kind, army.status) != (world.id, order.city_id, order.account_id, 'field', 'deployed')
                or not waiting(mission, plan) or plan.points[mission.step] != (order.x, order.y)
                or not mission.settled_us <= at < mission.due_us):
            raise RuntimeError('Reinforcement defense skipped its owned physical boundary')
        if load_state(db, world, provider, catalog).time_us != at:
            raise RuntimeError('Reinforcement defense skipped its provider economy boundary')
    result = []
    for mission in missions:
        provider = db.get(City, mission.city_id)
        army = db.get(Army, mission.army_id)
        assert provider is not None and army is not None
        # Revalidate exact recipient grant/relation/position and selective
        # dismissal through the existing stationary lifecycle. Invalid rights
        # return physically; hunger can destroy troops before a fight starts.
        settle_wait(db, world, provider, catalog, mission, at, announce=False, defending=True)
        plan = decode(mission)
        if mission.status != 'outbound' or not waiting(mission, plan):
            continue
        state = load_state(db, world, provider, catalog)
        stock = stock_state(mission, plan)
        supplied = (not stock.food_rate or mission.supplies['food'] > 0) and (
            not stock.fuel_rate or mission.supplies['fuel'] > 0)
        stacks = tuple(Stack('unit:'+s.unit, s.unit, s.count, s.wound_milli) for s in db.scalars(
            select(UnitStack).where(UnitStack.world_id == world.id, UnitStack.army_id == army.id,
                UnitStack.count > 0).order_by(UnitStack.unit)))
        side = Side(stacks, morale=state.morale, supply_permille=1000 if supplied else 250,
            commander_attack_permille=commander_attack(db, world, provider, catalog, army.id, at),
            faction=catalog.faction_profile(state.faction).combat())
        result.append(Defender(mission, provider, army, Formation(army.id, provider.id, provider.account_id, side)))
    return tuple(result)
