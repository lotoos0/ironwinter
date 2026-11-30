"""Special recruitment eligibility from durable owner-scoped PvE history."""
from uuid import UUID, uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.combat.models import Battle
from app.commanders.engine import Candidate
from app.commanders.rules import CommanderRules, SpecialCommander
from app.exploration.missions import Mission
from app.worlds.models import World


def candidates(rules: CommanderRules, world: UUID, owner: UUID) -> tuple[Candidate, ...]:
    return tuple(Candidate(uuid5(world, f"special-commander-1:{owner}:{name}"), -1, -1,
        name, special.rarity, dict(special.attributes), special.credits * 1000)
        for name, special in rules.special_commanders.items())


def unlocked(special: SpecialCommander, researched: list[str], expedition_kinds: list[str]) -> bool:
    return (set(special.technologies) <= set(researched)
            and len(set(expedition_kinds)) >= special.expedition_kinds)


def returned_kinds(db: Session, world: World, city: City, game_us: int, valid_kinds: set[str]) -> list[str]:
    """Victory alone is insufficient: the surviving army must actually return.

    Development battles, other owners, old worlds, recalled/lost missions and
    cooperative pending reward participation cannot grant this progression.
    """
    kind = Battle.effects["npc_kind"].astext
    return sorted(db.scalars(select(kind).join(Mission, Mission.battle_id == Battle.id).where(
        Mission.world_id == world.id, Mission.city_id == city.id, Mission.account_id == city.account_id,
        Mission.catalog_id == world.catalog_id, Mission.kind == "expedition",
        Mission.status == "completed", Mission.outcome == "victory", Mission.settled_us <= game_us,
        Battle.world_id == world.id, Battle.city_id == city.id, Battle.account_id == city.account_id,
        Battle.catalog_id == world.catalog_id, Battle.kind == "pve", kind.in_(valid_kinds)).distinct()))
