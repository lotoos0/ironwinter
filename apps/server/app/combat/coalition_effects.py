"""Per-owner v2 effects; native event admission/once-only recording stays outside."""
import hashlib
import json
from typing import Any, Literal
from uuid import UUID

from sqlalchemy.orm import Session

from app.cities.models import City, Plot
from app.combat.coalition import ALGORITHM, CoalitionResult, prepare_coalition
from app.combat.coalition_snapshot import CoalitionSnapshot, validate_snapshot
from app.combat.losses import apply_losses
from app.commanders.combat import contribution
from app.worlds.models import World
from app.worlds.service import world_catalog
from app.economy.persistence import load_state


def apply_formation_effects(db: Session, world: World, city: City, army_id: UUID, battle_id: UUID,
                            snapshot: CoalitionSnapshot, result: CoalitionResult, game_us: int,
                            plots: list[Plot], *, reward_source: Literal['npc_raid', 'pvp_city', 'pvp_field']) -> dict[str, Any]:
    """Trusted resolver output, under the same world event/report transaction.

    No legacy Snapshot/Side projection and no foreign garrison/population loss.
    This does not authorize an encounter, settle mission cargo/returns, record a
    report, grant recovery or bind PvP capture; those native consumers must wrap
    these effects before any integration guard can be removed.
    """
    catalog = world_catalog(db, world)
    if catalog.reinforcement is None and not (reward_source == 'pvp_field' and catalog.escort is not None):
        raise RuntimeError('Coalition effects require reinforcement world rules')
    validate_snapshot(snapshot)
    content_hash = hashlib.sha256(json.dumps(snapshot.military.model_dump(), sort_keys=True,
        separators=(',', ':')).encode()).hexdigest()
    if (snapshot.catalog_id != world.catalog_id or snapshot.source_army_id != army_id
            or result.algorithm != ALGORITHM or result.military_content_hash != content_hash
            or (result.seed, result.environment) != (snapshot.seed, snapshot.environment)
            or reward_source not in {'npc_raid', 'pvp_city', 'pvp_field'}
            or type(game_us) is not int or game_us < 0):
        raise RuntimeError('Coalition effects lost their world/source snapshot')
    source_side = 'attacker' if any(f.army_id == army_id for f in snapshot.attackers) else 'defender'
    initial = next(f for f in (*snapshot.attackers, *snapshot.defenders) if f.army_id == army_id)
    profiles = {**snapshot.military.units, **snapshot.military.defenses}
    initial = prepare_coalition((initial,), profiles)[0].formation
    matching = [f for f in (*result.attackers, *result.defenders) if f.initial.army_id == army_id]
    if len(matching) != 1:
        raise RuntimeError('Coalition result lost its owned formation')
    outcome = matching[0]
    if outcome not in (result.attackers if source_side == 'attacker' else result.defenders):
        raise RuntimeError('Coalition result changed its formation side')
    if (initial.city_id, initial.account_id) != (city.id, city.account_id) or outcome.initial != initial:
        raise RuntimeError('Coalition effects require the actual formation owner')
    if load_state(db, world, city, catalog).time_us != game_us:
        raise RuntimeError('Coalition effects skipped their owned economy boundary')
    rounds = [r.attacker_damage_credit if source_side == 'attacker' else r.defender_damage_credit for r in result.rounds]
    prefix = str(army_id)+':'
    credited = sum(value for row in rounds for key, value in row.items() if key.startswith(prefix))
    if credited != outcome.damage_dealt_milli:
        raise RuntimeError('Coalition contribution credit changed')
    effects = apply_losses(db, world, city, army_id, battle_id, initial.side.stacks, outcome.survivors,
        snapshot.military, game_us, plots)
    commander = contribution(db, world, city, catalog, army_id, battle_id, initial.side.commander_attack_permille,
        credited, outcome.withdrawn or result.winner not in {source_side, 'draw'}, game_us, reward_source)
    if commander is not None:
        effects['commander'] = commander
    effects['damage_dealt_milli'] = credited
    db.flush()
    return effects
