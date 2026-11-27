"""NPC population sources/sinks, called under the authoritative world lock."""
from uuid import uuid5

from pydantic import TypeAdapter
from sqlalchemy.orm import Session

from app.combat.engine import Side, Stack, prepare
from app.content import Catalog, canonical
from app.npc.engine import force, grow, loot, sites
from app.npc.models import Camp
from app.weather.engine import HOUR_US
from app.worlds.models import World, WorldClock

stacks_adapter: TypeAdapter[tuple[Stack, ...]] = TypeAdapter(tuple[Stack, ...])


def camp_stacks(camp: Camp, catalog: Catalog) -> tuple[Stack, ...]:
    assert catalog.military is not None
    stacks = stacks_adapter.validate_json(canonical(camp.units), strict=True)
    prepare(Side(stacks), catalog.military.units)
    return stacks


def initialize_camps(db: Session, world: World, catalog: Catalog) -> None:
    assert catalog.npc is not None
    for site in sites(world.seed,cooperative="industrial_colossus" in catalog.npc.camps):
        definition = catalog.npc.camps[site.kind]
        payload = stacks_adapter.dump_python(force(definition), mode="json")
        db.add(Camp(id=uuid5(world.id,f"npc-1:{site.kind}:{site.point[0]}:{site.point[1]}"),world_id=world.id,
            kind=site.kind,x=site.point[0],y=site.point[1],phase="active",stage=1,generation=0,changed_us=0,
            next_us=definition.growth_hours*HOUR_US if definition.maximum_stage>1 else None,
            units=payload,loot=loot(world.seed,site.point,0,1,definition)))
    db.flush()


def apply_camp_event(db: Session, world: World, catalog: Catalog, camp: Camp) -> None:
    if camp.world_id != world.id or catalog.npc is None or camp.next_us is None:
        raise RuntimeError("Invalid NPC lifecycle event")
    definition = catalog.npc.camps[camp.kind]
    at = camp.next_us
    if camp.phase == "ruins":
        camp.generation += 1
        camp.stage = 1
        units = force(definition)
        camp.phase = "active"
    else:
        units,camp.stage = grow(definition,camp_stacks(camp,catalog),camp.stage)
    camp.units = stacks_adapter.dump_python(units,mode="json")
    camp.changed_us = at
    camp.next_us = at+definition.growth_hours*HOUR_US if camp.stage<definition.maximum_stage else None
    camp.loot = loot(world.seed,(camp.x,camp.y),camp.generation,camp.stage,definition)
    clock = db.get(WorldClock,world.id)
    assert clock is not None
    clock.revision += 1
    # No broadcast of unseen NPC intelligence. Map reads apply player visibility.
    db.flush()
