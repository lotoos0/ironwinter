"""Once-only actual city-defense recovery, within the existing world transaction."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cities.models import City
from app.combat.models import Battle
from app.combat.service import decoded
from app.content import Catalog, catalog_id
from app.diplomacy.hostility import protection_end
from app.diplomacy.attack_models import CityAttack
from app.diplomacy.protection_models import BattleRecovery
from app.diplomacy.recovery import qualifying_defeat
from app.npc.raids import Raid
from app.worlds.models import World, WorldClock


def record(db: Session, world: World, city: City, catalog: Catalog, battle: Battle,
           revision: int) -> BattleRecovery | None:
    if (battle.world_id, battle.city_id, battle.account_id, battle.catalog_id) != (
            world.id, city.id, city.account_id, world.catalog_id) or city.world_id != world.id or catalog_id(catalog) != world.catalog_id:
        raise ValueError('Recovery requires the actual battle owner and world')
    if catalog.recovery is None or battle.kind not in {'raid', 'pvp'}:
        return None
    if battle.kind == 'pvp' and catalog.city_combat is None:
        return None
    existing = db.get(BattleRecovery, (world.id, battle.id))
    if existing is not None:
        return existing
    assert catalog.protection is not None
    clock = db.get(WorldClock, world.id)
    if clock is None or type(revision) is not int or clock.revision != revision:
        raise ValueError('Recovery must use the current world event revision')
    # An arbitrary recorded/development battle cannot manufacture a receipt.
    if battle.kind == 'raid':
        linked = db.scalar(select(Raid.id).where(Raid.world_id == world.id, Raid.city_id == city.id,
            Raid.account_id == city.account_id, Raid.battle_id == battle.id))
    else:
        linked = db.scalar(select(CityAttack.mission_id).where(CityAttack.world_id == world.id,
            CityAttack.target_city_id == city.id, CityAttack.target_account_id == city.account_id,
            CityAttack.defender_battle_id == battle.id, CityAttack.outcome == 'battle'))
    if linked is None:
        raise ValueError('Recovery requires the linked actual city encounter')
    if battle.snapshot.get('version') == 2:
        from app.diplomacy.reinforcement_raid_records import OwnedRaidReport, decoded as decoded_coalition
        from app.diplomacy.coalition_city_records import OwnedCityReport, decoded as decoded_city
        from app.diplomacy.coalition_recovery import qualifying_defeat as coalition_defeat
        owned: OwnedCityReport | OwnedRaidReport
        if battle.kind == 'pvp':
            owned = decoded_city(db, battle)
        else:
            owned = decoded_coalition(db, battle)
        if (owned.participant.role != 'garrison'
                or owned.snapshot.source_army_id != battle.army_id
                or owned.encounter.army_id != battle.army_id):
            raise ValueError('Coalition recovery requires the actual host garrison')
        loss = coalition_defeat(owned.snapshot, owned.result, catalog.recovery)
    else:
        snapshot, result = decoded(db, battle)
        loss = qualifying_defeat(snapshot, result, catalog.recovery, kind=battle.kind)
    if loss is None:
        return None
    receipt = BattleRecovery(world_id=world.id, battle_id=battle.id, city_id=city.id,
        account_id=city.account_id, catalog_id=world.catalog_id, world_revision=revision,
        issued_us=battle.game_us,
        until_us=protection_end(battle.game_us, catalog.protection.recovery_real_hours, clock.speed),
        initial_hp_milli=loss.initial_hp_milli, lost_hp_milli=loss.lost_hp_milli, lost_manpower=loss.lost_manpower)
    db.add(receipt)
    db.flush()
    return receipt
