"""Real accepted attack/support travel and rollback native v2 history components.

Source/initial forces/contact/provider spawn/dispatch sight/clock are explicit
boundaries. Component tests enter the final frame inside rollback transactions;
native combat tests reuse the same actual travel fixture for committed events.
"""
from dataclasses import replace
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.cities.models import Balance, City, Ledger, Plot
from app.combat.coalition import ALGORITHM, Formation, simulate
from app.combat.coalition_effects import apply_formation_effects
from app.combat.coalition_snapshot import CoalitionSnapshot
from app.combat.engine import Environment, Side, Stack
from app.combat.models import Battle, BattleRound
from app.combat.snapshot import fingerprint
from app.combat.service import defense_stacks, effective_catalog
from app.commanders.combat import attack as commander_attack
from app.content import Catalog, load_catalog
from app.database import database, sessions
from app.diplomacy import coalition_city_records as service
from app.diplomacy.coalition_city_models import CoalitionCityBattle, CoalitionCityPair, CoalitionCityParticipant, CoalitionCityRound
from app.diplomacy.reinforcement_defense import prepare_defenders
from app.diplomacy.reinforcement_dispatch import ReinforcementCommand
from app.diplomacy.reinforcement_permissions import current
from app.economy.kernel import replan_city, settle_economy_timeline
from app.economy.persistence import load_state
from app.exploration.geography import tile
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import attrition, save_stock, stock_state
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.exploration.provisions import consume_carried
from app.main import app
from app.military.models import UnitLedger, UnitStack
from app.military.persistence import garrison
from app.models import Account
from app.weather.engine import weather_at
from app.worlds.models import World
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_city_attacks import at, prepared, send as attack
from tests.test_interception_paid_air import finish
from tests.test_reinforcement_defense import drain
from tests.test_reinforcement_economy import add_force, relocate_new_city_near
from tests.test_reinforcement_permissions import change
from tests.test_reinforcement_runtime import send
from tests.test_relations_api import act, discover
from tests.test_commanders_api import acquire, listing


def incoming(operator, attacker, host, provider, *, provider_protected=False, provider_treaty=None,
             commanded=False, strong_attacker=False, extra_provider=None, extra_army=False):
    data = load_catalog('commander-capture-1').model_dump(exclude_unset=True)
    data['version'] = 'coalition-city-record-fixture'
    data['reinforcement'] = {'algorithm':'reinforcement-1', 'maximum_active_grants':32,
        'maximum_active_orders':16, 'maximum_station_seconds':3600}
    with patch('app.worlds.service.load_catalog', return_value=Catalog.model_validate(data)):
        wid, attacker_city, host_city, aid = prepared(operator, attacker, host, provider)
    if strong_attacker:
        with sessions.begin() as db:
            world = db.scalar(select(World).where(World.id == wid).with_for_update())
            catalog = world_catalog(db, world)
            city = db.get(City, attacker_city)
            city.population, city.workforce = 1000, 600
            old = db.get(UnitStack, (wid, aid, 'frost_riflemen'))
            count = old.count
            old.count, old.wound_milli = 0, 0
            db.add(UnitLedger(world_id=wid, army_id=aid, unit='frost_riflemen', delta=-count,
                reason='coalition_city_initial_fixture', correlation_id=uuid4(), game_us=0))
            db.add(UnitStack(world_id=wid, army_id=aid, unit='heavy_gunners', count=200, wound_milli=0))
            db.flush()
            db.add(UnitLedger(world_id=wid, army_id=aid, unit='heavy_gunners', delta=200,
                reason='coalition_city_initial_fixture', correlation_id=uuid4(), game_us=0))
            for resource in ('food', 'fuel'):
                balance = db.get(Balance, (wid, attacker_city, resource))
                target = catalog.base_capacity*catalog.quantity_scale
                delta = target-balance.amount
                balance.amount, balance.residual = target, 0
                if delta:
                    db.add(Ledger(world_id=wid, city_id=attacker_city, resource=resource, delta=delta,
                        reason='coalition_city_initial_fixture', correlation_id=uuid4(), game_us=0))
            replan_city(db, world, city, catalog)
    email = provider.get('/api/v1/auth/session').json()['email']
    with sessions() as db:
        actor = db.scalar(select(Account.id).where(Account.email == email))
        provider_city = db.scalar(select(City.id).where(City.world_id == wid, City.account_id == actor))
    relocate_new_city_near(wid, provider_city, host_city)
    discover(wid, host, provider_city)
    discover(wid, provider, attacker_city)
    if not provider_protected:
        assert act(provider, wid, attacker_city, 'declare_war', 0).status_code == 200
    if provider_treaty:
        discover(wid, attacker, provider_city)
        offered = act(attacker, wid, provider_city, 'propose', 1, relation=provider_treaty)
        assert offered.status_code == 200, offered.text
        pid = offered.json()['result']['relation']['proposal']['id']
        assert act(provider, wid, attacker_city, 'accept', 2, proposal_id=pid).status_code == 200
    change(wid, host, provider_city)
    army = add_force(wid, provider_city, provider)
    if commanded:
        choice = min(listing(provider, wid)['candidates'], key=lambda c:c['credits_milli'])
        hired = acquire(provider, wid, choice['id'])
        assert hired.status_code == 200, hired.text
        assigned = command(provider, f'/{wid}/commanders/change', {'commander_id':choice['id'],
            'action':'assign', 'role':'army', 'target_id':str(army)})
        assert assigned.status_code == 200, assigned.text
    with sessions() as db:
        permit = current(db, db.get(World, wid), host_city, provider_city)
        body = ReinforcementCommand(army_id=army, recipient_city_id=host_city,
            expected_permission_id=permit.id, station_seconds=3600, confirm_risk=True)
    support_id = UUID(send(wid, actor, body, uuid4()).result['mission_id'])
    support_ids = [support_id]
    if extra_army:
        additional = add_force(wid, provider_city, provider)
        support_ids.append(UUID(send(wid, actor, body.model_copy(update={'army_id': additional}), uuid4()).result['mission_id']))
    if extra_provider is not None:
        joined = command(extra_provider, f'/{wid}/join', {'city_name': 'Additional city defender', 'faction': 'black_oil'})
        assert joined.status_code == 200, joined.text
        extra_city = UUID(joined.json()['result']['city_id'])
        relocate_new_city_near(wid, extra_city, host_city)
        discover(wid, host, extra_city)
        discover(wid, extra_provider, attacker_city)
        assert act(extra_provider, wid, attacker_city, 'declare_war', 0).status_code == 200
        change(wid, host, extra_city)
        extra_force = add_force(wid, extra_city, extra_provider)
        with sessions() as db:
            permit = current(db, db.get(World, wid), host_city, extra_city)
            extra_actor = db.get(City, extra_city).account_id
            extra_body = body.model_copy(update={'army_id': extra_force, 'expected_permission_id': permit.id})
        support_ids.append(UUID(send(wid, extra_actor, extra_body, uuid4()).result['mission_id']))
    with sessions() as db:
        arrival = max(m.started_us+sum(decode(m).durations_us[:decode(m).turn_index])
            for m in (db.get(Mission, mid) for mid in support_ids))
    at(wid, arrival)
    with patch('app.diplomacy.attacks.visible_at', return_value=True):
        accepted = attack(attacker, wid, aid, host_city)
    assert accepted.status_code == 200, accepted.text
    incoming_id = UUID(accepted.json()['result']['mission_id'])
    with sessions() as db:
        mission = db.get(Mission, incoming_id)
        plan = decode(mission)
        cut = mission.started_us+sum(plan.durations_us[:plan.turn_index])
    at(wid, cut-1)
    return wid, incoming_id, support_id, cut, host_city


def frame(db, wid, incoming_id, cut, host_city):
    world, catalog, host = drain(db, wid, host_city, cut)
    mission = db.get(Mission, incoming_id)
    attacker_city = db.get(City, mission.city_id)
    state, _ = settle_economy_timeline(db, world, attacker_city, catalog, cut)
    assert state.time_us == cut
    plan = decode(mission)
    assert mission.step+1 == plan.turn_index and mission.due_us == cut
    stock = stock_state(mission, plan)
    mission.supplies = consume_carried(stock, mission.supplies, cut-mission.settled_us)
    mission.settled_us, mission.step = cut, plan.turn_index
    assert attrition(db, world, attacker_city, catalog, mission, stock) > 0
    save_stock(mission, stock)
    support = prepare_defenders(db, world, host, catalog, cut)
    assert len(support) == 1
    state = load_state(db, world, host, catalog)
    military = effective_catalog(catalog.military, state)
    plots = list(db.scalars(select(Plot).where(Plot.world_id == wid, Plot.city_id == host.id)))
    garrison_army = garrison(db, host)
    def troops(aid):
        return tuple(Stack('unit:'+s.unit, s.unit, s.count, s.wound_milli) for s in db.scalars(
            select(UnitStack).where(UnitStack.world_id == wid, UnitStack.army_id == aid, UnitStack.count > 0).order_by(UnitStack.unit)))
    astate = load_state(db, world, attacker_city, catalog)
    supplied = (not stock.food_rate or mission.supplies['food'] > 0) and (not stock.fuel_rate or mission.supplies['fuel'] > 0)
    attacker = Formation(mission.army_id, attacker_city.id, attacker_city.account_id,
        Side(troops(mission.army_id), morale=astate.morale, supply_permille=1000 if supplied else 250,
            commander_attack_permille=commander_attack(db, world, attacker_city, catalog, mission.army_id, cut),
            faction=catalog.faction_profile(astate.faction).combat()))
    defender = Formation(garrison_army.id, host.id, host.account_id,
        Side(troops(garrison_army.id)+defense_stacks(plots, military), morale=state.morale,
            supply_permille=state.plan.military_supply_permille,
            commander_attack_permille=commander_attack(db, world, host, catalog, garrison_army.id, cut),
            faction=catalog.faction_profile(state.faction).combat()))
    position = db.get(CityPosition, (wid, host.id))
    snapshot = CoalitionSnapshot(2, ALGORITHM, world.catalog_id, military, service.seed_for(world, mission),
        Environment(tile(world.seed, (position.x, position.y)).terrain, weather_at(world.seed, host.region, cut).temperature),
        (attacker,), (defender, *(p.formation for p in support)), garrison_army.id)
    result = simulate(military, snapshot.attackers, snapshot.defenders, snapshot.environment, snapshot.seed)
    owners = {attacker.army_id:attacker_city, defender.army_id:host, **{p.army.id:p.city for p in support}}
    effects = {f.army_id:apply_formation_effects(db, world, owners[f.army_id], f.army_id,
        service.battle_id(mission.id, f.army_id), replace(snapshot, source_army_id=f.army_id), result, cut,
        plots if f.army_id == garrison_army.id else [], reward_source='pvp_city')
        for f in (*snapshot.attackers, *snapshot.defenders)}
    return world, mission, snapshot, result, effects


def cleanup(provider, wid, support_id, incoming_id):
    recalled = command(provider, f'/{wid}/missions/{support_id}/recall', {})
    assert recalled.status_code == 200, recalled.text
    finish(wid, incoming_id)
    finish(wid, support_id)


def test_actual_native_city_history_shared_rounds_private_http_replay_and_identical_receipts():
    with player(admin=True) as operator, player() as attacker, player() as host, player() as provider:
        wid, incoming_id, support_id, cut, host_city = incoming(operator, attacker, host, provider)
        with sessions() as db:
            world, mission, snapshot, result, effects = frame(db, wid, incoming_id, cut, host_city)
            reports = service.record(db, world, mission, snapshot, result, effects)
            assert len(reports) == 3
            assert db.scalar(select(func.count()).select_from(CoalitionCityBattle).where(CoalitionCityBattle.world_id == wid)) == 1
            assert db.scalar(select(func.count()).select_from(CoalitionCityRound).where(CoalitionCityRound.world_id == wid)) == len(result.rounds)
            assert db.scalar(select(func.count()).select_from(CoalitionCityPair).where(CoalitionCityPair.world_id == wid)) == 2
            assert db.scalar(select(func.count()).select_from(BattleRound).where(BattleRound.world_id == wid)) == 0
            assert [r.id for r in service.record(db, world, mission, snapshot, result, effects)] == [r.id for r in reports]
            with pytest.raises(RuntimeError, match='owned receipt conflict'):
                service.record(db, world, mission, snapshot, result, {**effects, reports[0].army_id:{}})
            accounts = {c.get('/api/v1/auth/session').json()['email']:c for c in (attacker, host, provider)}
            previous = app.dependency_overrides.get(database)
            app.dependency_overrides[database] = lambda: db
            try:
                for report in reports:
                    assert service.decoded(db, report).result == result
                    email = db.get(Account, report.account_id).email
                    own = accounts[email]
                    path = f'/api/v1/worlds/{wid}/reports/{report.id}'
                    response = own.get(path)
                    assert response.status_code == 200, response.text
                    assert response.json()['version'] == 2 and response.json()['army_id'] == str(report.army_id)
                    assert response.json()['effects']['population_lost'] == effects[report.army_id]['population_lost']
                    checked = own.get(path+'/replay')
                    assert checked.status_code == 200 and checked.json()['matches']
                    assert checked.json()['replay_hash'] == report.result_hash
                    for other in (client for client in accounts.values() if client is not own):
                        assert other.get(path).status_code == 404
                        assert other.get(path+'/replay').status_code == 404
            finally:
                if previous is None:
                    del app.dependency_overrides[database]
                else:
                    app.dependency_overrides[database] = previous
            for table, assignment in [('coalition_city_battles','world_revision=world_revision+1'),
                    ('coalition_city_rounds','sequence=sequence'), ('coalition_city_participants','role=role'),
                    ('coalition_city_pairs','mission_id=mission_id')]:
                for statement in (f'UPDATE {table} SET {assignment}', f'DELETE FROM {table}'):
                    with pytest.raises(DBAPIError, match='immutable'):
                        with db.begin_nested():
                            db.execute(text(statement+' WHERE world_id=:wid'), {'wid':wid})
            attacking = next(r for r in reports if r.snapshot['source_side'] == 'attacker')
            defending = next(r for r in reports if r.snapshot['source_side'] == 'defender')
            with pytest.raises(DBAPIError, match='actual opposing participants'):
                with db.begin_nested():
                    db.add(CoalitionCityPair(world_id=wid, mission_id=mission.id,
                        attacker_battle_id=defending.id, defender_battle_id=attacking.id))
                    db.flush()
            foreign = next(r for r in reports if r.army_id != mission.army_id and r.army_id != snapshot.source_army_id)
            with pytest.raises(DBAPIError, match='host is not its actual garrison'):
                with db.begin_nested():
                    fake = Battle(id=uuid4(), world_id=wid, army_id=foreign.army_id, city_id=foreign.city_id,
                        account_id=foreign.account_id, catalog_id=foreign.catalog_id, kind='pvp', game_us=cut,
                        request_hash=foreign.request_hash, snapshot=foreign.snapshot, snapshot_hash=fingerprint(foreign.snapshot),
                        result=foreign.result, result_hash=foreign.result_hash, effects=foreign.effects)
                    db.add(fake)
                    db.flush()
                    db.add(CoalitionCityParticipant(world_id=wid, battle_id=fake.id, mission_id=mission.id,
                        army_id=fake.army_id, city_id=fake.city_id, account_id=fake.account_id,
                        support_mission_id=None, role='garrison'))
                    db.flush()
            db.rollback()
        cleanup(provider, wid, support_id, incoming_id)
