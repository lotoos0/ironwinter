"""Private v2 presentation and real deterministic replay of shared raid history.

Callers must first select the exact owned Battle. Never serialize other owners'
effects, commander rewards or private report headers from the shared encounter.
"""
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.combat.coalition import simulate
from app.combat.coalition_snapshot import result_adapter
from app.combat.models import Battle
from app.combat.schemas import CoalitionBattleDetail, CoalitionEffects, ReplayView
from app.combat.snapshot import fingerprint
from app.diplomacy.reinforcement_raid_records import decoded
from app.diplomacy.reinforcement_raid_models import ReinforcementRaidParticipant
from app.diplomacy.coalition_city_records import decoded as decoded_city
from app.diplomacy.coalition_city_models import CoalitionCityParticipant
from app.diplomacy.field_reports import OwnedFieldReport, decoded as decoded_field
from app.diplomacy.interception_battles import FieldParticipant


def is_field(battle: Battle) -> bool:
    return battle.kind == 'pvp' and battle.snapshot.get('encounter_kind') == 'field'


def detail(db: Session, battle: Battle) -> CoalitionBattleDetail:
    from app.combat.service import summary

    owned = decoded_field(db, battle) if is_field(battle) else (
        decoded_city(db, battle) if battle.kind == 'pvp' else decoded(db, battle))
    snapshot, result = owned.snapshot, owned.result
    profiles = {**snapshot.military.units, **snapshot.military.defenses}
    used = {stack.unit for formation in (*result.attackers, *result.defenders)
        for stack in formation.initial.side.stacks}
    # Select only frozen public encounter labels, never another owner's effects.
    if isinstance(owned, OwnedFieldReport):
        query = select(Battle.army_id, Battle.snapshot, Battle.snapshot_hash).join(FieldParticipant,
            (FieldParticipant.world_id == Battle.world_id) & (FieldParticipant.battle_id == Battle.id))
        query = query.where(FieldParticipant.world_id == battle.world_id,
            FieldParticipant.mission_id == owned.mission_id)
    elif battle.kind == 'pvp':
        binding = db.get(CoalitionCityParticipant, (battle.world_id, battle.id))
        assert binding is not None
        query = select(Battle.army_id, Battle.snapshot, Battle.snapshot_hash).join(CoalitionCityParticipant,
            (CoalitionCityParticipant.world_id == Battle.world_id) & (CoalitionCityParticipant.battle_id == Battle.id))
        query = query.where(CoalitionCityParticipant.world_id == battle.world_id,
            CoalitionCityParticipant.mission_id == binding.mission_id)
    else:
        raid_binding = db.get(ReinforcementRaidParticipant, (battle.world_id, battle.id))
        assert raid_binding is not None
        query = select(Battle.army_id, Battle.snapshot, Battle.snapshot_hash).join(ReinforcementRaidParticipant,
            (ReinforcementRaidParticipant.world_id == Battle.world_id) & (ReinforcementRaidParticipant.battle_id == Battle.id))
        query = query.where(ReinforcementRaidParticipant.world_id == battle.world_id,
            ReinforcementRaidParticipant.raid_id == raid_binding.raid_id)
    labels = db.execute(query)
    names = {}
    kinds: dict[str, Literal['garrison', 'field']] = {}
    for army_id, header, header_hash in labels:
        if fingerprint(header) != header_hash:
            raise RuntimeError('Reinforcement report label integrity failure')
        names[str(army_id)] = str(header['army_name'])
        if header['army_kind'] not in {'garrison', 'field'}:
            raise RuntimeError('Reinforcement report army kind integrity failure')
        kinds[str(army_id)] = 'garrison' if header['army_kind'] == 'garrison' else 'field'
    return CoalitionBattleDetail(**summary(battle, len(result.rounds)).model_dump(),
        seed=str(snapshot.seed), catalog_id=battle.catalog_id,
        military_content_hash=result.military_content_hash, environment=result.environment,
        attackers=result.attackers, defenders=result.defenders,
        attacker_recon=result.attacker_recon, defender_recon=result.defender_recon,
        profiles={unit: profiles[unit] for unit in sorted(used)},
        formation_names=names, formation_kinds=kinds,
        round_details=list(result.rounds), effects=CoalitionEffects.model_validate(battle.effects))


def replay(db: Session, battle: Battle) -> ReplayView:
    owned = decoded_field(db, battle) if is_field(battle) else (
        decoded_city(db, battle) if battle.kind == 'pvp' else decoded(db, battle))
    snapshot = owned.snapshot
    actual = simulate(snapshot.military, snapshot.attackers, snapshot.defenders,
        snapshot.environment, snapshot.seed)
    replay_hash = fingerprint({'result': result_adapter.dump_python(actual, mode='json', exclude_none=True),
        'effects': battle.effects})
    return ReplayView(battle_id=battle.id, matches=actual == owned.result and replay_hash == battle.result_hash,
        stored_hash=battle.result_hash, replay_hash=replay_hash)
