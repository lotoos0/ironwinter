"""Actual owned v2 commander mutation, rolled back before real journeys finish.

Source/force/contact/clock/environment/opposing formation are explicit component
boundaries. This is not a native admitted PvP battle/report/capture receipt.
"""
from dataclasses import replace
from uuid import UUID, uuid4

import pytest

from app.combat.coalition import ALGORITHM, Formation, simulate
from app.combat.coalition_effects import apply_formation_effects
from app.combat.coalition_snapshot import CoalitionSnapshot
from app.combat.engine import Environment, Side, Stack
from app.commanders.custody import prepare_formation
from app.commanders.models import Commander, CommanderReward
from app.database import sessions
from app.diplomacy.reinforcement_defense import prepare_defenders
from app.economy.kernel import replan_city
from app.military.models import UnitLedger, UnitStack
from app.military.persistence import garrison
from tests.test_city import player
from tests.test_reinforcement_defense import drain
from tests.test_reinforcement_raid_records import cleanup, departed


def test_real_owned_rewards_and_survivors_prepare_only_actual_losing_commander_then_roll_back():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, _, body, mid, _, boundary = departed(operator, host, provider, commanded=True)
        with sessions() as db:
            world, catalog, recipient = drain(db, wid, body.recipient_city_id, boundary)
            context, = prepare_defenders(db, world, recipient, catalog, boundary)
            army = garrison(db, recipient)
            # Explicit native owner force/population boundary, not paid recruitment.
            recipient.population, recipient.workforce = 1000, 600
            db.add(UnitStack(world_id=wid, army_id=army.id, unit='heavy_gunners', count=200, wound_milli=0))
            db.flush()
            db.add(UnitLedger(world_id=wid, army_id=army.id, unit='heavy_gunners', delta=200,
                reason='coalition_custody_force_fixture', correlation_id=uuid4(), game_us=boundary))
            replan_city(db, world, recipient, catalog)
            opponent = Formation(army.id, recipient.id, recipient.account_id,
                Side((Stack('unit:heavy_gunners', 'heavy_gunners', 200),)))
            snapshot = CoalitionSnapshot(2, ALGORITHM, world.catalog_id, catalog.military, 123,
                Environment('frozen_plains', -20), (opponent,), (context.formation,), context.army.id)
            result = simulate(snapshot.military, snapshot.attackers, snapshot.defenders, snapshot.environment, snapshot.seed)
            assert result.winner == 'attacker' and all(s.count == 0 for s in result.defenders[0].survivors)
            bid = uuid4()
            effect = apply_formation_effects(db, world, context.city, context.army.id, bid,
                snapshot, result, boundary, [], reward_source='pvp_city')
            apply_formation_effects(db, world, recipient, army.id, uuid4(), replace(snapshot, source_army_id=army.id),
                result, boundary, [], reward_source='pvp_city')
            commander = UUID(effect['commander']['id'])
            assert db.get(Commander, commander).condition == 'wounded'
            with pytest.raises(ValueError, match='actual losing city'):
                prepare_formation(db, world, recipient, catalog, bid, snapshot, result,
                    context.army.id, boundary, effect)
            # A matching pure result is insufficient if actual human army
            # ownership or applied survivor rows no longer match the source.
            original_count = db.get(UnitStack, (wid, army.id, 'heavy_gunners')).count
            db.get(UnitStack, (wid, army.id, 'heavy_gunners')).count -= 1
            with pytest.raises(ValueError, match='already applied native survivors'):
                prepare_formation(db, world, context.city, catalog, bid, snapshot, result,
                    context.army.id, boundary, effect)
            db.get(UnitStack, (wid, army.id, 'heavy_gunners')).count = original_count
            assert db.get(Commander, commander).condition == 'wounded'
            forged = replace(snapshot, attackers=(replace(opponent, account_id=uuid4()),))
            forged_result = simulate(forged.military, forged.attackers, forged.defenders, forged.environment, forged.seed)
            with pytest.raises(ValueError, match='actual native army owner'):
                prepare_formation(db, world, context.city, catalog, bid, forged, forged_result,
                    context.army.id, boundary, effect)
            with pytest.raises(ValueError, match='actual losing commander battle effect'):
                prepare_formation(db, world, context.city, catalog, bid, snapshot, result,
                    context.army.id, boundary, effect, reward_source='npc_raid')
            data = snapshot.military.model_dump()
            data['units']['frost_riflemen']['hp'] += 1
            changed_military = type(snapshot.military).model_validate(data)
            with pytest.raises(ValueError, match='frozen troop/combat definitions'):
                prepare_formation(db, world, context.city, catalog, bid, replace(snapshot, military=changed_military),
                    result, context.army.id, boundary, effect)
            candidate = prepare_formation(db, world, context.city, catalog, bid, snapshot, result,
                context.army.id, boundary, effect)
            assert candidate is not None and candidate.captor_army_id == army.id
            row = db.get(Commander, commander)
            reward = db.get(CommanderReward, (wid, commander, bid))
            assert row.condition == effect['commander']['condition'] == 'captured'
            assert row.army_id is None and row.role is None
            assert reward.details['battle_effect'] == effect['commander']
            assert row.unavailable_until_us == effect['commander']['capture']['release_due_us']
            assert effect['commander']['capture']['ransom_quantity'] > 0
            db.rollback()  # No native PvP receipt has authorized persistence.
        with sessions() as db:
            assert db.get(Commander, commander).condition == 'ready'
            assert db.get(UnitStack, (wid, body.army_id, 'frost_riflemen')).count == 5
            assert db.get(CommanderReward, (wid, commander, bid)) is None
        cleanup(provider, wid, mid)
