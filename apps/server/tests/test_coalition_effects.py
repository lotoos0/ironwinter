"""Real calculated v2 effects against native rows, rolled back before return.

Source/initial forces/contact/clock and pure opponent/environment inputs are
explicit fixtures. These tests do not claim a native admitted NPC/PvP encounter,
stored private v2 report or normal paid military/defense construction acceptance.
"""
from dataclasses import replace
from uuid import UUID, uuid4, uuid5

import pytest
from sqlalchemy import func, select

from app.cities.models import Plot
from app.combat.coalition import ALGORITHM, Formation, simulate
from app.combat.coalition_effects import apply_formation_effects
from app.combat.coalition_snapshot import CoalitionSnapshot
from app.combat.engine import Environment, Side, Stack
from app.combat.losses import apply_losses
from app.combat.service import defense_stacks, effective_catalog
from app.commanders.models import Commander, CommanderReward
from app.database import sessions
from app.diplomacy.reinforcement_defense import prepare_defenders
from app.economy.kernel import replan_city
from app.economy.persistence import load_state
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.military.models import Army, UnitLedger, UnitStack
from tests.test_city import command, player
from tests.test_city_attacks import at
from tests.test_commanders_api import acquire, listing
from tests.test_interception_paid_air import finish
from tests.test_reinforcement_defense import drain
from tests.test_reinforcement_dispatch import scenario
from tests.test_reinforcement_economy import add_force
from tests.test_reinforcement_runtime import launched, send
from tests.test_relations_api import setup


def battle(world, catalog, formations, source, enemy_count=50, *, military=None, enemy_unit='frost_riflemen'):
    npc = Formation(uuid5(world.id, 'effects-npc-army-fixture'), uuid5(world.id, 'effects-npc-city-fixture'),
        uuid5(world.id, 'effects-npc-owner-fixture'), Side((Stack('npc:unit', enemy_unit, enemy_count),)))
    snapshot = CoalitionSnapshot(2, ALGORITHM, world.catalog_id, military or catalog.military, 123,
        Environment('frozen_plains', -20), (npc,), tuple(formations), source)
    return snapshot, simulate(snapshot.military, snapshot.attackers, snapshot.defenders, snapshot.environment, snapshot.seed)


def test_actual_losses_change_only_provider_rows_and_cannot_apply_twice_to_stale_frame():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, cid, _, body, _, _, mid, _, arrival = launched(operator, host, provider)
        at(wid, arrival)
        with sessions() as db:
            cut = arrival+123000000
            world, catalog, recipient = drain(db, wid, body.recipient_city_id, cut)
            context, = prepare_defenders(db, world, recipient, catalog, cut)
            snapshot, result = battle(world, catalog, [context.formation], context.army.id)
            outcome = result.defenders[0]
            lost = 5-outcome.survivors[0].count
            assert lost > 0
            provider_before, host_before = context.city.population, recipient.population
            bid = uuid4()
            effects = apply_formation_effects(db, world, context.city, context.army.id, bid,
                snapshot, result, cut, [], reward_source='npc_raid')
            assert effects['units_lost'] == {'frost_riflemen': lost}
            assert context.city.population == provider_before-lost*catalog.military.units['frost_riflemen'].manpower
            assert recipient.population == host_before and effects['buildings'] == []
            assert db.get(UnitStack, (wid, context.army.id, 'frost_riflemen')).count == outcome.survivors[0].count
            ledger_before = db.scalar(select(func.count()).select_from(UnitLedger).where(UnitLedger.correlation_id == bid))
            assert ledger_before == 1
            with pytest.raises(RuntimeError, match='omitted owned troops|snapshot changed'):
                apply_formation_effects(db, world, context.city, context.army.id, bid,
                    snapshot, result, cut, [], reward_source='npc_raid')
            assert db.scalar(select(func.count()).select_from(UnitLedger).where(UnitLedger.correlation_id == bid)) == ledger_before
            db.rollback()  # No native encounter/report has authorized persistence yet.
        finish(wid, mid)


@pytest.mark.parametrize('bad', ['owner', 'plots', 'healing', 'credit', 'catalog', 'source'])
def test_owned_or_result_frame_forgery_cannot_redirect_population_units_buildings_or_rewards(bad):
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, _, _, body, _, _, mid, _, arrival = launched(operator, host, provider)
        at(wid, arrival)
        with sessions() as db:
            cut = arrival+123000000
            world, catalog, recipient = drain(db, wid, body.recipient_city_id, cut)
            context, = prepare_defenders(db, world, recipient, catalog, cut)
            snapshot, result = battle(world, catalog, [context.formation], context.army.id)
            city, plots = context.city, []
            if bad == 'owner':
                city = recipient
            elif bad == 'plots':
                plots = list(db.scalars(select(Plot).where(Plot.world_id == wid, Plot.city_id == recipient.id)))
            elif bad == 'healing':
                outcome = result.defenders[0]
                healed = replace(outcome.survivors[0], count=6, wound_milli=0)
                result = replace(result, defenders=(replace(outcome, survivors=(healed,)),))
            elif bad == 'credit':
                result = replace(result, defenders=(replace(result.defenders[0], damage_dealt_milli=999999),))
            elif bad == 'catalog':
                result = replace(result, military_content_hash='0'*64)
            populations = context.city.population, recipient.population
            with pytest.raises(RuntimeError):
                apply_formation_effects(db, world, city, context.army.id, uuid4(), snapshot,
                    result, cut, plots, reward_source='development' if bad == 'source' else 'npc_raid')
            assert (context.city.population, recipient.population) == populations
            assert db.get(UnitStack, (wid, context.army.id, 'frost_riflemen')).count == 5
            assert db.scalar(select(func.count()).select_from(CommanderReward).where(CommanderReward.world_id == wid)) == 0
            db.rollback()
        finish(wid, mid)


def test_retained_world_without_reinforcement_policy_cannot_use_new_coalition_effects():
    from app.worlds.models import World
    from app.worlds.service import world_catalog
    from app.cities.models import City
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, (_, cid) = setup(operator, host, provider, ruleset='city-combat-1')
        formed = command(provider, f'/{wid}/armies', {'name': 'Retained empty field army'})
        assert formed.status_code == 200, formed.text
        aid = UUID(formed.json()['result']['army_id'])
        with sessions() as db:
            world, city = db.get(World, wid), db.get(City, cid)
            catalog = world_catalog(db, world)
            snapshot, result = battle(world, catalog, [Formation(aid, cid, city.account_id, Side(()))], aid)
            before = city.population
            with pytest.raises(RuntimeError, match='require reinforcement world rules'):
                apply_formation_effects(db, world, city, aid, uuid4(), snapshot, result, 0, [], reward_source='npc_raid')
            assert city.population == before


def test_two_paid_assigned_commanders_receive_only_their_own_capped_actual_damage_credit():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, cid, actor, body = scenario(operator, host, provider, maximum_orders=2)
        second = add_force(wid, cid, provider)
        commanders = []
        for army in (body.army_id, second):
            option = min((c for c in listing(provider, wid)['candidates'] if UUID(c['id']) not in commanders),
                key=lambda c: c['credits_milli'])
            hired = acquire(provider, wid, option['id'])
            assert hired.status_code == 200, hired.text
            assigned = command(provider, f'/{wid}/commanders/change', {'commander_id': option['id'],
                'action': 'assign', 'role': 'army', 'target_id': str(army)})
            assert assigned.status_code == 200, assigned.text
            commanders.append(UUID(option['id']))
        mids = [UUID(send(wid, actor, b, uuid4()).result['mission_id'])
            for b in (body, body.model_copy(update={'army_id': second}))]
        with sessions() as db:
            arrival = max(db.get(Mission, mid).started_us+sum(decode(db.get(Mission, mid)).durations_us[
                :decode(db.get(Mission, mid)).turn_index]) for mid in mids)
        at(wid, arrival)
        with sessions() as db:
            cut = arrival+123000000
            world, catalog, recipient = drain(db, wid, body.recipient_city_id, cut)
            contexts = prepare_defenders(db, world, recipient, catalog, cut)
            snapshot, result = battle(world, catalog, [c.formation for c in contexts], contexts[0].army.id, enemy_count=1)
            assert result.winner == 'defender'
            effects = []
            for context in contexts:
                own = replace(snapshot, source_army_id=context.army.id)
                bid = uuid5(context.army.id, 'effects-contribution-fixture')
                effect = apply_formation_effects(db, world, context.city, context.army.id, bid,
                    own, result, cut, [], reward_source='npc_raid')
                outcome = next(f for f in result.defenders if f.initial.army_id == context.army.id)
                commander = UUID(effect['commander']['id'])
                receipt = db.get(CommanderReward, (wid, commander, bid))
                assert receipt.details['base_xp'] == min(250, outcome.damage_dealt_milli//10000)
                assert db.get(Commander, commander).experience == effect['commander']['experience_gained']
                effects.append(effect)
            enemy = result.attackers[0]
            actual_hp_loss = catalog.military.units['frost_riflemen'].hp*1000-sum(
                s.count*catalog.military.units[s.unit].hp*1000-s.wound_milli for s in enemy.survivors)
            assert sum(e['damage_dealt_milli'] for e in effects) == actual_hp_loss
            assert all(e['damage_dealt_milli'] < actual_hp_loss for e in effects)
            assert {UUID(e['commander']['id']) for e in effects} == set(commanders)
            assert db.scalar(select(func.count()).select_from(CommanderReward).where(CommanderReward.world_id == wid)) == 2
            db.rollback()
        for mid in mids:
            finish(wid, mid)


def test_host_structure_effects_use_real_garrison_and_canonicalize_mixed_stack_order():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, _, _, body, _, _, mid, _, arrival = launched(operator, host, provider)
        at(wid, arrival)
        with sessions() as db:
            cut = arrival+123000000
            world, catalog, recipient = drain(db, wid, body.recipient_city_id, cut)
            army = db.scalar(select(Army).where(Army.world_id == wid, Army.city_id == recipient.id, Army.kind == 'garrison'))
            plots = list(db.scalars(select(Plot).where(Plot.world_id == wid, Plot.city_id == recipient.id)))
            fort = next(p for p in plots if p.building is None)
            # Explicit initial garrison/defense boundary; not paid construction.
            fort.building, fort.level, fort.condition = 'fortification', 1, 1000
            db.add(UnitStack(world_id=wid, army_id=army.id, unit='frost_riflemen', count=3, wound_milli=0))
            db.flush()
            db.add(UnitLedger(world_id=wid, army_id=army.id, unit='frost_riflemen', delta=3,
                reason='coalition_host_force_fixture', correlation_id=uuid4(), game_us=cut))
            replan_city(db, world, recipient, catalog)
            state = load_state(db, world, recipient, catalog)
            military = effective_catalog(catalog.military, state)
            # Deliberately unit-first, unlike canonical defense-first result.
            side = Side((Stack('unit:frost_riflemen', 'frost_riflemen', 3),)+defense_stacks(plots, military))
            host_force = Formation(army.id, recipient.id, recipient.account_id, side)
            snapshot, result = battle(world, catalog, [host_force], army.id, enemy_count=100,
                military=military, enemy_unit='siege_mortar')
            effects = apply_formation_effects(db, world, recipient, army.id, uuid4(), snapshot,
                result, cut, plots, reward_source='npc_raid')
            assert effects['buildings'] and fort.condition < 1000
            assert effects['population_lost'] > 0
            db.rollback()
        finish(wid, mid)


def test_shared_loss_owner_and_population_preflight_leave_units_unchanged_on_failure():
    with player(admin=True) as operator, player() as host, player() as provider:
        wid, _, _, body, _, _, mid, _, arrival = launched(operator, host, provider)
        at(wid, arrival)
        with sessions() as db:
            cut = arrival+123000000
            world, catalog, recipient = drain(db, wid, body.recipient_city_id, cut)
            context, = prepare_defenders(db, world, recipient, catalog, cut)
            _, result = battle(world, catalog, [context.formation], context.army.id)
            outcome = result.defenders[0]
            assert outcome.survivors[0].count == 0
            for city, code in [(recipient, 'actual army owner'), (context.city, 'exceeds residents')]:
                if city is context.city:
                    city.population, city.workforce = 1, 1
                with pytest.raises(RuntimeError, match=code):
                    apply_losses(db, world, city, context.army.id, uuid4(), context.formation.side.stacks,
                        outcome.survivors, catalog.military, cut, [])
                assert db.get(UnitStack, (wid, context.army.id, 'frost_riflemen')).count == 5
            db.rollback()
        finish(wid, mid)
