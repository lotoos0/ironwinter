"""Paid capture/ransom progression: only source-at-creation, seed and clock fixtures.

No stock, units, equipment, population, observations or combat outcome grants.
The source remains deliberately unavailable in production selectors.
"""
from unittest.mock import patch
from uuid import UUID, uuid4

from sqlalchemy import func, select

from app.cities.models import Ledger
from app.commanders.custody_models import CommanderCapture, CaptureResolution
from app.commanders.models import Commander, EquipmentLedger
from app.combat.models import Battle
from app.content import load_catalog
from app.database import sessions
from app.diplomacy.attack_models import CityAttack
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.military.models import Army, UnitLedger
from tests.test_capture_release import totals, assert_payment
from tests.test_city import command, player
from tests.test_city_attack_progression import paid_prepared, new_worker_at, refresh_paid_sight
from tests.test_commanders_api import acquire, listing
from tests.test_rail_intercity import fund, priorities, build, finish_job
from tests.test_relations_api import act


def test_paid_commander_gear_army_scouting_capture_and_ransom_survive_worker_restart():
    with player(admin=True) as operator, player() as attacker, player() as defender:
        # Versioned source boundary only; no rule edits or selector promotion.
        with patch('app.worlds.service.load_catalog', return_value=load_catalog('commander-capture-1')):
            wid, a, d, aid, _ = paid_prepared(operator, attacker, defender, attacker_recruits=201, extra_housing=10)
        roster = listing(defender, wid)
        candidate = min(roster['candidates'], key=lambda row: row['credits_milli'])
        fund(defender, wid, {'credits': candidate['credits_milli'] + 600000})
        candidate = min(listing(defender, wid)['candidates'], key=lambda row: row['credits_milli'])
        hired = acquire(defender, wid, candidate['id'])
        assert hired.status_code == 200, hired.text
        cid = UUID(hired.json()['result']['commander_id'])
        # A long natural population-growth winter wears down heating. Pay for
        # an actual upgrade/repair and warm the workshop; do not grant gear or
        # set building condition/temperature directly.
        build(defender, wid, 0, 'generator')
        state = defender.get(f'/api/v1/worlds/{wid}/city').json()
        generator = next(p for p in state['plots'] if p['number'] == 0)
        fund(defender, wid, generator['repair_quote']['cost'])
        generator = next(p for p in defender.get(f'/api/v1/worlds/{wid}/city').json()['plots'] if p['number'] == 0)
        repaired = command(defender, f'/{wid}/city/repair', {'plot': 0, 'expected_condition': generator['condition']})
        assert repaired.status_code == 200, repaired.text
        finish_job(wid, UUID(repaired.json()['result']['job_id']))
        warmed = command(defender, f'/{wid}/city/survival', {'setting': 3, 'automation': True, 'reserve_hours': 1,
            'priorities': ['heating', 'industry', 'food', 'civic', 'construction', 'extraction']})
        assert warmed.status_code == 200, warmed.text
        item = 'winter_coat'
        rules = load_catalog('commander-capture-1')
        fund(defender, wid, {r: v*rules.quantity_scale for r, v in rules.commanders.equipment[item].cost.items()})
        crafted = command(defender, f'/{wid}/equipment/craft', {'item': item})
        assert crafted.status_code == 200, crafted.text
        equipped = command(defender, f'/{wid}/commanders/change', {'commander_id': str(cid), 'action': 'equip', 'item': item})
        assert equipped.status_code == 200, equipped.text
        priorities(defender, wid)
        with sessions() as db:
            gid = db.scalar(select(Army.id).where(Army.world_id == wid, Army.city_id == d, Army.kind == 'garrison'))
            row = db.get(Commander, cid)
            original = (row.account_id, row.city_id, dict(row.base_attributes), dict(row.equipment))
        assigned = command(defender, f'/{wid}/commanders/change', {'commander_id': str(cid), 'action': 'assign', 'role': 'army', 'target_id': str(gid)})
        assert assigned.status_code == 200, assigned.text
        with sessions() as db:
            scout = db.scalar(select(Army.id).where(Army.world_id == wid, Army.city_id == a, Army.name == 'Paid attack scout'))
        refresh_paid_sight(attacker, wid, scout, d)
        assert act(defender, wid, a, 'declare_war', 0).status_code == 200
        quoted = attacker.get(f'/api/v1/worlds/{wid}/missions/city-attack-quote', params={'army_id': aid, 'target_city_id': str(d)})
        assert quoted.status_code == 200, quoted.text
        quote = quoted.json()
        sent = command(attacker, f'/{wid}/missions/city-attack', {'army_id': aid, 'target_city_id': str(d), 'confirm_losses': True,
            'expected_pair_revision': quote['pair_revision'], 'expected_revision': quote['world_revision']})
        assert sent.status_code == 200, sent.text
        mid = UUID(sent.json()['result']['mission_id'])
        with sessions() as db:
            mission = db.get(Mission, mid)
            arrival = mission.started_us + sum(decode(mission).durations_us[:decode(mission).turn_index])
        new_worker_at(wid, arrival)
        with sessions() as db:
            encounter = db.get(CityAttack, (wid, mid))
            battle = db.get(Battle, encounter.defender_battle_id)
            assert encounter.outcome == 'battle' and battle.result['winner'] == 'attacker'
            capture = db.scalar(select(CommanderCapture).where(CommanderCapture.world_id == wid))
            assert capture is not None, battle.result
            assert capture.commander_id == cid and capture.city_id == d and capture.captor_city_id == a
            assert capture.captured_us == arrival
            row = db.get(Commander, cid)
            assert row.condition == 'captured' and row.role is None
            assert (row.account_id, row.city_id, row.base_attributes, row.equipment) == original
            experience = row.experience
            capture_id, price = capture.id, capture.ransom_quantity
        body = {'capture_id': str(capture_id), 'action': 'ransom', 'confirm': True}
        # Long ordinary tax income has filled the captor treasury. No payment
        # may disappear into a full destination; real purchases free capacity.
        unchanged = totals(wid, [a, d])
        blocked = command(defender, f'/{wid}/commanders/captures/resolve', body)
        assert blocked.status_code == 409 and blocked.json()['detail'] == 'ransom_capacity'
        assert totals(wid, [a, d]) == unchanged
        spent = 0
        for option in sorted(listing(attacker, wid)['candidates'], key=lambda row: row['credits_milli'], reverse=True):
            assert not option['recruited']
            purchase = acquire(attacker, wid, option['id'])
            assert purchase.status_code == 200, purchase.text
            spent += option['credits_milli']
            if spent >= price:
                break
        assert spent >= price
        before = totals(wid, [a, d])
        key = uuid4()
        paid = command(defender, f'/{wid}/commanders/captures/resolve', body, key)
        assert paid.status_code == 200, paid.text
        new_worker_at(wid, arrival)
        assert command(defender, f'/{wid}/commanders/captures/resolve', body, key).json() == paid.json()
        after = totals(wid, [a, d])
        assert after[a] - before[a] == before[d] - after[d] > 0
        assert sum(before.values()) == sum(after.values())
        assert_payment(wid, price)
        for client, direction in [(defender, 'owned'), (attacker, 'held')]:
            history = client.get(f'/api/v1/worlds/{wid}/commanders/captures', params={'direction': direction}).json()
            assert len(history) == 1 and history[0]['status'] == 'ransom' and history[0]['paid_quantity'] == price
            assert history[0]['commander_id'] == (str(cid) if direction == 'owned' else None)
        restored = command(defender, f'/{wid}/commanders/change', {'commander_id': str(cid), 'action': 'assign', 'role': 'industry', 'target_id': str(d)})
        assert restored.status_code == 200, restored.text
        with sessions() as db:
            row = db.get(Commander, cid)
            assert row.condition == 'ready' and row.role == 'industry' and row.experience == experience
            assert (row.account_id, row.city_id, row.base_attributes, row.equipment) == original
            assert db.scalar(select(func.count()).select_from(CaptureResolution).where(CaptureResolution.world_id == wid)) == 1
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid, Ledger.city_id == d, Ledger.reason == 'commander_recruitment')) == 1
            assert db.scalar(select(func.count()).select_from(EquipmentLedger).where(EquipmentLedger.world_id == wid)) > 0
            assert db.scalar(select(func.count()).select_from(EquipmentLedger).where(EquipmentLedger.world_id == wid, EquipmentLedger.reason.like('%fixture%'))) == 0
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid, Ledger.reason.like('%fixture%'))) == 0
            assert db.scalar(select(func.count()).select_from(UnitLedger).where(UnitLedger.world_id == wid, UnitLedger.reason.like('%fixture%'))) == 0
