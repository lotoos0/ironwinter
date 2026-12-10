"""Owned unit/population/building effects shared by retained and coalition combat."""
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City, Plot
from app.combat.engine import HP_SCALE, Side, Stack, prepare
from app.combat.rules import MilitaryCatalog
from app.economy.engine import FACTOR, ceil_div
from app.military.models import Army, UnitLedger, UnitStack
from app.worlds.models import World


def building_hp(plot: Plot, military: MilitaryCatalog) -> int:
    assert plot.building is not None
    effective = max(0, plot.condition*FACTOR-plot.combat_residual)
    return military.defenses[plot.building].hp*plot.level*effective//FACTOR


def apply_losses(db: Session, world: World, city: City, army_id: UUID, battle_id: UUID,
                 initial: tuple[Stack, ...], survivors: tuple[Stack, ...], military: MilitaryCatalog,
                 game_us: int, plots: list[Plot]) -> dict[str, Any]:
    """Caller owns event admission, once-only report receipt and transaction.

    Check the complete owned frame before any loss. A foreign city/army/plot,
    omitted troop, stale snapshot or fabricated healing cannot redirect effects.
    """
    army = db.get(Army, army_id)
    if (city.world_id != world.id or army is None or (army.world_id, army.city_id, army.account_id) != (
            world.id, city.id, city.account_id) or type(game_us) is not int or game_us < 0):
        raise RuntimeError('Battle loss requires the actual army owner and time')
    if any((p.world_id, p.city_id) != (world.id, city.id) for p in plots) or (plots and army.kind != 'garrison'):
        raise RuntimeError('Battle buildings require the actual host garrison')
    profiles = {**military.units, **military.defenses}
    prepare(Side(initial), profiles)
    remaining = {s.identifier: s for s in survivors}
    if len(remaining) != len(survivors) or set(remaining) != {s.identifier for s in initial}:
        raise RuntimeError('Battle survivor identities changed')
    troops = {s.unit: s for s in db.scalars(select(UnitStack).where(UnitStack.world_id == world.id,
        UnitStack.army_id == army_id, UnitStack.count > 0))}
    if set(troops) != {s.unit for s in initial if s.identifier == 'unit:'+s.unit}:
        raise RuntimeError('Battle unit snapshot omitted owned troops')
    manpower_lost = 0
    for before in initial:
        after = remaining[before.identifier]
        hp = profiles[before.unit].hp*HP_SCALE
        if (after.unit != before.unit or type(after.count) is not int or type(after.wound_milli) is not int
                or not 0 <= after.count <= before.count or not 0 <= after.wound_milli < hp
                or (after.count == 0 and after.wound_milli != 0)
                or after.count*hp-after.wound_milli > before.count*hp-before.wound_milli):
            raise RuntimeError('Battle cannot create or heal units')
        if before.identifier == 'unit:'+before.unit:
            row = troops.get(before.unit)
            if row is None or (row.count, row.wound_milli) != (before.count, before.wound_milli):
                raise RuntimeError('Battle unit snapshot changed before settlement')
            manpower_lost += (before.count-after.count)*military.units[before.unit].manpower
        elif before.identifier == 'defense:'+before.unit and army.kind == 'garrison' and before.unit in military.defenses:
            health = sum(building_hp(p, military) for p in plots if p.building == before.unit)
            if health != before.count*hp-before.wound_milli:
                raise RuntimeError('Battle building snapshot changed before settlement')
        else:
            raise RuntimeError('Battle stack has no owned unit or host building')
    if manpower_lost > city.population:
        raise RuntimeError('Battle population loss exceeds residents')
    effects: dict[str, Any] = {'population_before': city.population, 'units_lost': {}, 'buildings': []}
    for before in initial:
        after = remaining[before.identifier]
        if before.identifier == 'unit:'+before.unit:
            row = troops[before.unit]
            lost = before.count-after.count
            row.count, row.wound_milli = after.count, after.wound_milli
            if lost:
                effects['units_lost'][before.unit] = lost
                db.add(UnitLedger(world_id=world.id, army_id=army_id, unit=before.unit, delta=-lost,
                    reason='battle_casualties', correlation_id=battle_id, game_us=game_us))
        else:
            profile = military.defenses[before.unit]
            damage = (before.count-after.count)*profile.hp*HP_SCALE-before.wound_milli+after.wound_milli
            for plot in sorted((p for p in plots if p.building == before.unit), key=lambda p: p.number):
                absorbed = min(damage, building_hp(plot, military))
                if absorbed:
                    old_condition, old_residual = plot.condition, plot.combat_residual
                    effective = max(0, old_condition*FACTOR-old_residual
                        -ceil_div(absorbed*FACTOR, profile.hp*plot.level))
                    plot.condition = ceil_div(effective, FACTOR)
                    plot.combat_residual = plot.condition*FACTOR-effective
                    effects['buildings'].append({'plot': plot.number, 'building': before.unit,
                        'before': old_condition, 'after': plot.condition, 'residual_before': old_residual,
                        'residual_after': plot.combat_residual, 'damage_milli': absorbed})
                damage -= absorbed
    city.population -= manpower_lost
    effects.update(population_after=city.population, population_lost=manpower_lost)
    return effects
