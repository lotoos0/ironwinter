"""Physical mission item cargo shares the world's casualty/return transaction."""
from uuid import UUID

from sqlalchemy.orm import Session

from app.cities.models import City
from app.commanders.loot import EquipmentCargo, bulk, fit
from app.commanders import persistence
from app.content import Catalog, canonical
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.exploration.missions import Mission
from app.exploration.provisions import Provisions, fit_cargo
from app.worlds.models import World


def read(mission: Mission, catalog: Catalog | None = None) -> EquipmentCargo:
    cargo = EquipmentCargo.model_validate_json(canonical(mission.equipment_cargo or {}))
    if cargo.source_id is not None and mission.battle_id is not None and cargo.source_id != mission.battle_id:
        raise RuntimeError("Equipment cargo source differs from recorded battle")
    if catalog is not None:
        items = set(cargo.carried) | set(cargo.delivered) | set(cargo.abandoned)
        if items and (catalog.commanders is None or not items <= set(catalog.commanders.equipment)):
            raise RuntimeError("Equipment cargo is incompatible with the world catalog")
    return cargo


def write(mission: Mission, cargo: EquipmentCargo) -> None:
    mission.equipment_cargo = cargo.model_dump(mode="json", exclude_defaults=True)


def carried_bulk(mission: Mission, catalog: Catalog) -> int:
    cargo = read(mission, catalog)
    if not cargo.carried:
        return 0
    assert catalog.commanders is not None
    return bulk(catalog.commanders, cargo.carried)


def fit_mission(mission: Mission, catalog: Catalog, stock: Provisions, priority: list[str]) -> None:
    cargo = read(mission, catalog)
    if not cargo.carried:
        mission.supplies, mission.loot = fit_cargo(stock, mission.supplies, mission.loot, priority)
        return
    assert catalog.commanders is not None
    supplies, _ = fit_cargo(stock, mission.supplies, {}, priority)
    room = max(0, stock.cargo_milli * Q - sum(supplies.values())) // Q
    kept, lost = fit(catalog.commanders, cargo.carried, room)
    cargo.carried = kept
    for item, count in lost.items():
        cargo.abandoned[item] = cargo.abandoned.get(item, 0) + count
    equipment_bulk = bulk(catalog.commanders, kept)
    stock.cargo_milli -= equipment_bulk
    try:
        mission.supplies, mission.loot = fit_cargo(stock, supplies, mission.loot, priority)
    finally:
        stock.cargo_milli += equipment_bulk
    write(mission, cargo)


def collect(mission: Mission, catalog: Catalog, stock: Provisions,
            source_id: UUID, items: dict[str, int]) -> dict[str, int]:
    cargo = read(mission, catalog)
    if cargo.source_id is not None:
        raise RuntimeError("Equipment loot already assigned to this mission")
    assert catalog.commanders is not None and catalog.npc is not None
    bulk(catalog.commanders, items)
    cargo.source_id, cargo.carried = source_id, dict(items)
    write(mission, cargo)
    fit_mission(mission, catalog, stock, catalog.npc.loot_priority)
    return dict(read(mission, catalog).carried)


def abandon(mission: Mission) -> None:
    cargo = read(mission)
    for item, count in cargo.carried.items():
        cargo.abandoned[item] = cargo.abandoned.get(item, 0) + count
    cargo.carried = {}
    write(mission, cargo)


def deliver(db: Session, world: World, city: City, catalog: Catalog, mission: Mission) -> dict[str, int]:
    if (mission.world_id, mission.city_id, mission.account_id, mission.catalog_id) != (
            world.id, city.id, city.account_id, world.catalog_id):
        raise RuntimeError("Cross-world equipment delivery")
    cargo = read(mission, catalog)
    if not cargo.carried:
        return {}
    assert catalog.commanders is not None
    inventory = persistence.inventory(db, city)
    delivered: dict[str, int] = {}
    for item, count in cargo.carried.items():
        accepted = min(count, max(0, 10000 - inventory.get(item, 0)))
        if accepted:
            inventory[item] = inventory.get(item, 0) + accepted
            delivered[item] = accepted
            cargo.delivered[item] = cargo.delivered.get(item, 0) + accepted
        if count > accepted:
            cargo.abandoned[item] = cargo.abandoned.get(item, 0) + count - accepted
    persistence.save_inventory(db, city, catalog.commanders, inventory,
        reason="expedition_loot", correlation_id=mission.id, game_us=mission.settled_us)
    cargo.carried = {}
    write(mission, cargo)
    return delivered
