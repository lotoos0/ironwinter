"""npc-1 deterministic geography and force growth, independent of human input."""
from dataclasses import dataclass

from app.combat.engine import Stack
from app.exploration.geography import Point, region, sample, spawn_slots
from app.npc.rules import CampDefinition


@dataclass(frozen=True)
class CampSite:
    kind: str
    point: Point


def sites(seed: int, *, cooperative: bool = False) -> tuple[CampSite, ...]:
    slots = spawn_slots(seed)
    result = [CampSite("raider_camp", (x+4, y+4)) for x,y in slots]
    regions: set[int] = set()
    for x,y in slots:
        number = region((x-4,y+4))
        if number not in regions:
            result.append(CampSite("abandoned_depot",(x-4,y+4)))
            regions.add(number)
    for x,y in slots[:16]:
        result.append(CampSite("automaton_site",(x+4,y-4)))
    if cooperative:
        result.extend(CampSite("industrial_colossus",(x-4,y-4)) for x,y in slots[:16])
    return tuple(result)


def force(definition: CampDefinition) -> tuple[Stack, ...]:
    return tuple(Stack("npc:"+unit, unit, count) for unit,count in sorted(definition.units.items()))


def grow(definition: CampDefinition, stacks: tuple[Stack, ...], stage: int) -> tuple[tuple[Stack, ...], int]:
    if not 1 <= stage <= definition.maximum_stage:
        raise ValueError("Invalid NPC growth stage")
    if stage == definition.maximum_stage:
        return stacks, stage
    current = {stack.unit:stack for stack in stacks}
    for unit,count in definition.growth_units.items():
        before = current.get(unit, Stack("npc:"+unit,unit,0))
        current[unit] = Stack(before.identifier,unit,before.count+count,before.wound_milli)
    return tuple(current[unit] for unit in sorted(current)), stage+1


def loot(seed: int, camp: Point, generation: int, stage: int, definition: CampDefinition) -> dict[str,int]:
    if generation < 0 or not 1 <= stage <= definition.maximum_stage:
        raise ValueError("Invalid NPC reward generation/stage")
    return {resource:amount*1000*stage*(800+sample(seed,"npc-1","loot",*camp,generation,resource)%401)//1000
            for resource,amount in definition.loot.items()}
