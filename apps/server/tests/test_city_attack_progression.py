"""Paid PvP progression; only natural seed and clock are fixtures.

No stock, units, population, morale, observations, positions, combat results or
recovery grants. Both ordinary players pay authored costs and use real commands.
"""
import json
import subprocess
import sys
from unittest.mock import patch
from uuid import UUID, uuid4

from sqlalchemy import func, select

from app.cities.models import Ledger
from app.combat.models import Battle
from app.content import load_catalog
from app.database import sessions
from app.diplomacy.attack_models import CityAttack
from app.diplomacy.protection_models import BattleRecovery
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.exploration.models import CityPosition, Observation
from app.military.models import Army, UnitLedger, UnitStack
from app.worlds.models import World, WorldClock
from tests.test_city import command, player
from tests.test_market_api import tick
from tests.test_rail_intercity import build, finish_job, fund, priorities
from tests.test_relations_api import act, listing, setup


def owned_army(client, wid, source, count, name):
    formed = command(client, f'/{wid}/armies', {'name': name})
    assert formed.status_code == 200, formed.text
    aid = formed.json()['result']['army_id']
    moved = command(client, f'/{wid}/armies/transfer', {'source_id': str(source),
        'target_id': aid, 'unit': 'frost_riflemen', 'count': count})
    assert moved.status_code == 200, moved.text
    return aid


def new_worker_at(wid, timestamp):
    with sessions.begin() as db:
        db.scalar(select(World).where(World.id == wid).with_for_update())
        clock = db.get(WorldClock, wid)
        assert timestamp >= clock.game_us
        clock.game_us = timestamp
    subprocess.run([sys.executable, '-c', 'from uuid import UUID; from app.worker import process_world; '
        f"[process_world(UUID('{wid}')) for _ in range(128)]"], check=True, timeout=60)


def refresh_paid_sight(client, wid, army_id, target_id):
    with sessions() as db:
        position = db.get(CityPosition, (wid, target_id))
        point = {'x': position.x, 'y': position.y}
        mission = db.scalar(select(Mission).where(Mission.world_id == wid,
            Mission.army_id == army_id, Mission.status != 'completed'))
        end = max(db.get(WorldClock, wid).game_us, mission.started_us + decode(mission).duration_us) if mission else None
    if end is not None:
        new_worker_at(wid, end)
    sent = command(client, f'/{wid}/missions/scout', {'army_id': str(army_id), **point})
    assert sent.status_code == 200, sent.text
    with sessions() as db:
        mission = db.get(Mission, UUID(sent.json()['result']['mission_id']))
        arrival = mission.started_us + sum(decode(mission).durations_us[:decode(mission).turn_index])
    new_worker_at(wid, arrival)
    assert listing(client, wid, target_id).status_code == 200


def paid_prepared(operator, attacker, defender, *, ruleset='city-combat-1', attacker_recruits=81, extra_housing=0):
    # Default uses actual operator selection; callers must label any source-only
    # boundary. This helper never grants stock, units or observations.
    with patch('app.worlds.service.secrets.randbits', return_value=46):
        wid, (a, d) = setup(operator, attacker, defender, ruleset=ruleset)
    assert listing(attacker, wid, d).status_code == listing(defender, wid, a).status_code == 404
    for client in [attacker, defender]:
        build(client, wid, 0, 'generator')
        priorities(client, wid)
        for plot, kind in [(1, 'command_center'), (2, 'coal_mine'), (3, 'housing'),
                (4, 'greenhouse'), (5, 'iron_mine'), (6, 'steelworks'), (9, 'power_plant'),
                (2, 'coal_mine'), (2, 'coal_mine'), (2, 'coal_mine'), (7, 'workshop'),
                (6, 'steelworks'), (5, 'iron_mine'), (8, 'barracks'), (3, 'housing'), (3, 'housing')]:
            build(client, wid, plot, kind)
    # A larger force needs actual housing, food, heat and population growth
    # so reserving recruits does not starve the training/industry crews.
    for plot, kind in [(0, 'generator'), (3, 'housing'), (3, 'housing'),
            (3, 'housing'), (3, 'housing'), (4, 'greenhouse')]:
        build(attacker, wid, plot, kind)
    if extra_housing:
        # Expand into ordinary unlocked plots rather than repeatedly paying
        # exponential upgrades on a single existing residential building.
        build(attacker, wid, 1, 'command_center')
        for index in range(extra_housing):
            build(attacker, wid, 10 + index % 2, 'housing')
    rules = load_catalog(ruleset).survival
    assert rules is not None and rules.growth_people_milli_per_hour > 0
    required_workers = max(140, attacker_recruits + 59)
    required_population = (required_workers*100 + rules.workforce_percent-1)//rules.workforce_percent
    initial_population = attacker.get(f'/api/v1/worlds/{wid}/city').json()['population']
    # Real authored growth is only0.2people/hour. Bound the wait by the actual
    # additional population needed, plus24weather/rounding batches; no grant.
    growth_per_batch = rules.growth_people_milli_per_hour*6
    batches = max(120, (max(0, required_population-initial_population)*1000 + growth_per_batch-1)//growth_per_batch + 24)
    for _ in range(batches):
        state = attacker.get(f'/api/v1/worlds/{wid}/city').json()
        if state['workforce'] >= required_workers:
            break
        tick(wid, 6*3600)
    else:
        raise AssertionError(('Normal population did not staff the paid army', state['population'], state['workforce']))
    garrisons, costs = {}, {}
    for client, cid, count in [(attacker, a, attacker_recruits), (defender, d, 21)]:
        military = client.get(f'/api/v1/worlds/{wid}/military').json()
        unit_cost = next(row['unit_cost'] for row in military['catalog'] if row['unit'] == 'frost_riflemen')
        cost = {resource: amount*count for resource, amount in unit_cost.items()}
        fund(client, wid, cost)
        priorities(client, wid, industry=True)
        recruited = command(client, f'/{wid}/military/recruit', {'plot': 8, 'unit': 'frost_riflemen', 'count': count})
        assert recruited.status_code == 200, recruited.text
        jid = UUID(recruited.json()['result']['job_id'])
        # The previous80half-hour bound covers81recruits. Larger paid batches
        # need proportionate bounded work time at the same actual efficiency.
        finish_job(wid, jid, batches=max(80, (count*80 + 80)//81))
        priorities(client, wid)
        with sessions() as db:
            gid = db.scalar(select(Army.id).where(Army.world_id == wid, Army.city_id == cid, Army.kind == 'garrison'))
            assert db.get(UnitStack, (wid, gid, 'frost_riflemen')).count == count
            reserved = dict(db.execute(select(Ledger.resource, Ledger.delta).where(
                Ledger.world_id == wid, Ledger.correlation_id == jid, Ledger.reason == 'recruitment_reservation')).all())
            assert reserved == {resource: -amount for resource, amount in cost.items()}
        garrisons[cid], costs[str(cid)] = gid, cost
    attack_army = owned_army(attacker, wid, garrisons[a], attacker_recruits - 1, 'Paid city attack force')
    scouts = {a: owned_army(attacker, wid, garrisons[a], 1, 'Paid attack scout'),
              d: owned_army(defender, wid, garrisons[d], 1, 'Paid defense scout')}
    with sessions() as db:
        positions = {cid: (db.get(CityPosition, (wid, cid)).x, db.get(CityPosition, (wid, cid)).y) for cid in [a, d]}
    # Reciprocal real scouting creates remembered contacts; no observe()
    # helper or visible_at patch grants either target authority.
    for client, cid, other in [(defender, d, a), (attacker, a, d)]:
        sent = command(client, f'/{wid}/missions/scout', {'army_id': scouts[cid],
            'x': positions[other][0], 'y': positions[other][1]})
        assert sent.status_code == 200, sent.text
        mid = UUID(sent.json()['result']['mission_id'])
        with sessions() as db:
            m = db.get(Mission, mid)
            arrival = m.started_us+sum(decode(m).durations_us[:decode(m).turn_index])
        new_worker_at(wid, arrival)
        with sessions() as db:
            army = db.get(Army, UUID(scouts[cid]))
            seen = db.get(Observation, (wid, army.account_id, *positions[other]))
            assert seen and seen.payload['city']['city_id'] == str(other)
        assert listing(client, wid, other).status_code == 200
    return wid, a, d, attack_army, costs


def test_paid_two_city_heavy_defeat_grants_recovery_and_returns_real_loot_after_restart():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        wid, a, d, attack_army, costs = paid_prepared(operator, attacker, defender)
        # Explicit ordinary political hostility removes any still-active
        # defender beginner window without editing anchors or waiting fixtures.
        assert act(defender, wid, a, 'declare_war', 0).status_code == 200
        quote = attacker.get(f'/api/v1/worlds/{wid}/missions/city-attack-quote',
            params={'army_id': attack_army, 'target_city_id': str(d)})
        assert quote.status_code == 200, quote.text
        q = quote.json()
        key = uuid4()
        body = {'army_id': attack_army, 'target_city_id': str(d), 'confirm_losses': True,
                'expected_pair_revision': q['pair_revision'], 'expected_revision': q['world_revision']}
        sent = command(attacker, f'/{wid}/missions/city-attack', body, key)
        assert sent.status_code == 200, sent.text
        assert command(attacker, f'/{wid}/missions/city-attack', body, key).json() == sent.json()
        mid = UUID(sent.json()['result']['mission_id'])
        with sessions() as db:
            m = db.get(Mission, mid)
            arrival = m.started_us+sum(decode(m).durations_us[:decode(m).turn_index])
        new_worker_at(wid, arrival)
        with sessions() as db:
            order, m = db.get(CityAttack, (wid, mid)), db.get(Mission, mid)
            assert order.outcome == 'battle', order.outcome
            abid, dbid = order.attacker_battle_id, order.defender_battle_id
            battle = db.get(Battle, dbid)
            assert battle.result['winner'] == 'attacker', battle.result
            assert sum(s['count'] for s in battle.snapshot['attacker']['stacks']) == 80
            assert sum(s['count'] for s in battle.snapshot['defender']['stacks']) == 20
            receipt = db.get(BattleRecovery, (wid, dbid))
            assert receipt and receipt.lost_manpower >= 10
            assert receipt.lost_hp_milli*1000 >= receipt.initial_hp_milli*500
            assert receipt.issued_us == arrival
            assert receipt.until_us-arrival == 24*3600*1000000
            assert m.status == 'returning'
            loot = dict(m.loot)
            assert loot
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid,
                Ledger.correlation_id == mid, Ledger.reason == 'city_attack_loot')) == 0
            end = m.started_us+decode(m).duration_us
        protection = f'/api/v1/worlds/{wid}/diplomacy/protection'
        assert defender.get(protection).json()['kind'] == 'recovery'
        assert defender.get(protection).json()['remaining_real_us'] == 24*3600*1000000
        for client, own, foreign in [(attacker, abid, dbid), (defender, dbid, abid)]:
            assert client.get(f'/api/v1/worlds/{wid}/reports/{own}/replay').json()['matches']
            assert client.get(f'/api/v1/worlds/{wid}/reports/{foreign}').status_code == 404
        new_worker_at(wid, end)
        new_worker_at(wid, end)
        with sessions() as db:
            assert db.get(Mission, mid).status == 'completed'
            credited = dict(db.execute(select(Ledger.resource, func.sum(Ledger.delta)).where(
                Ledger.world_id == wid, Ledger.correlation_id == mid, Ledger.reason == 'city_attack_loot')
                .group_by(Ledger.resource)).all())
            lost = dict(db.execute(select(Ledger.resource, func.sum(Ledger.delta)).where(
                Ledger.world_id == wid, Ledger.correlation_id == mid, Ledger.reason == 'pvp_city_loss')
                .group_by(Ledger.resource)).all())
            assert credited == loot and lost == {r: -amount for r, amount in loot.items()}
            assert db.scalar(select(func.count()).select_from(BattleRecovery).where(
                BattleRecovery.world_id == wid, BattleRecovery.battle_id == dbid)) == 1
            assert db.scalar(select(func.count()).select_from(CityAttack).where(CityAttack.world_id == wid)) == 1
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid,
                Ledger.reason == 'admin_development_grant')) == 0
            assert db.scalar(select(func.count()).select_from(UnitLedger).where(UnitLedger.world_id == wid,
                UnitLedger.reason.in_(['pvp_strength_fixture', 'recovery_boundary_fixture', 'admin_development_grant']))) == 0
        print('PAID_CITY_COMBAT_CASE '+json.dumps({'world': str(wid), 'attacker_city': str(a),
            'defender_city': str(d), 'attack_mission': str(mid), 'attacker_battle': str(abid),
            'defender_battle': str(dbid), 'paid_costs': costs, 'loot_milli': loot,
            'attacker': attacker.get('/api/v1/auth/session').json()['email'],
            'defender': defender.get('/api/v1/auth/session').json()['email']}, sort_keys=True))
