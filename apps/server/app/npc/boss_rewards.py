"""Damage-weighted integer rewards; never credit a city before physical delivery."""
from uuid import UUID, uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.combat.engine import HP_SCALE, Stack
from app.content import Catalog
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.exploration.missions import Mission
from app.exploration.provisions import Provisions
from app.npc.boss_models import BossContribution, BossReward
from app.npc.models import Camp
from app.simulation.models import Outbox
from app.worlds.models import World, WorldClock


def split_rewards(weights: dict[UUID,int], resources: dict[str,int]) -> dict[UUID,dict[str,int]]:
    if (not weights or any(type(v) is not int or v<=0 for v in weights.values())
            or any(type(v) is not int or v<0 for v in resources.values())):
        raise ValueError("Invalid boss contribution/reward quantities")
    total = sum(weights.values())
    result: dict[UUID,dict[str,int]] = {account:{} for account in weights}
    for resource,amount in resources.items():
        shares = {account:amount*weight//total for account,weight in weights.items()}
        order = sorted(weights,key=lambda a:(-(amount*weights[a]%total),a))
        for account in order[:amount-sum(shares.values())]:
            shares[account] += 1
        for account,share in shares.items():
            if share:
                result[account][resource] = share
    return result


def contribute(db: Session, world: World, camp: Camp, account: UUID, catalog: Catalog,
               before: tuple[Stack,...], after: tuple[Stack,...]) -> None:
    assert catalog.military is not None
    military = catalog.military
    def health(stacks: tuple[Stack,...]) -> int:
        return sum(s.count*military.units[s.unit].hp*HP_SCALE-s.wound_milli for s in stacks)
    damage = max(0,health(before)-health(after))
    if not damage:
        return
    record = db.get(BossContribution,(world.id,camp.id,camp.generation,account))
    if record is None:
        db.add(BossContribution(world_id=world.id,camp_id=camp.id,generation=camp.generation,account_id=account,damage_milli=damage))
    else:
        record.damage_milli += damage
    db.flush()


def award(db: Session, world: World, camp: Camp, at: int, expires: int) -> None:
    rows = list(db.scalars(select(BossContribution).where(BossContribution.world_id==world.id,
        BossContribution.camp_id==camp.id,BossContribution.generation==camp.generation)))
    if not rows:
        return
    resources = {r:camp.loot.get(r,0)+camp.salvage.get(r,0) for r in camp.loot.keys()|camp.salvage.keys()}
    shares = split_rewards({r.account_id:r.damage_milli for r in rows},resources)
    clock = db.get(WorldClock,world.id)
    assert clock is not None
    for account,amounts in shares.items():
        reward_id = uuid5(camp.id,f"boss-share-1:{camp.generation}:{account}")
        db.add(BossReward(id=reward_id,world_id=world.id,camp_id=camp.id,generation=camp.generation,account_id=account,
            created_us=at,expires_us=expires,original=amounts.copy(),remaining=amounts.copy()))
        clock.revision += 1
        db.add(Outbox(world_id=world.id,account_id=account,revision=clock.revision,kind="boss_reward_available",
            payload={"entity_id":str(reward_id)},published=False))
    db.flush()


def collect(db: Session, world: World, city: City, catalog: Catalog, mission: Mission, stock: Provisions) -> None:
    assert catalog.npc is not None
    reward = db.get(BossReward,mission.boss_reward_id)
    camp = db.get(Camp,mission.camp_id)
    if (reward is None or camp is None or reward.world_id!=world.id or reward.account_id!=city.account_id
            or reward.camp_id!=camp.id or camp.phase!="ruins" or camp.generation!=reward.generation
            or reward.expires_us<=mission.settled_us):
        mission.outcome = "reward_expired"
        return
    room = max(0,stock.cargo_milli*Q-sum(mission.supplies.values()))//Q
    remaining = reward.remaining.copy()
    carried = {}
    for resource in catalog.npc.loot_priority:
        taken = min(room,remaining.get(resource,0))
        if taken:
            carried[resource] = taken
            remaining[resource] -= taken
            room -= taken
    reward.remaining = {r:a for r,a in remaining.items() if a>0}
    mission.loot = carried
    mission.outcome = "reward_loaded" if carried else "reward_empty"
