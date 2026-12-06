"""Paid ordinary-player defense against authored NPC raids, no strength grants.

Only exact source selection, deterministic seed and isolated paused clock are
fixtures. This is intentionally not a fabricated heavy-defeat acceptance case.
"""
import json
import subprocess
import sys
from datetime import UTC, datetime
from unittest.mock import patch
from uuid import UUID

from sqlalchemy import func, select

from app.cities.models import Ledger
from app.combat.models import Battle
from app.content import load_catalog
from app.database import sessions
from app.diplomacy.protection_models import BattleRecovery
from app.military.models import Army, UnitLedger, UnitStack
from app.npc.raids import Raid
from app.simulation.clock import game_time
from app.worlds.models import WorldClock
from tests.test_city import admin_command, command, player
from tests.test_market_api import tick
from tests.test_rail_intercity import build, finish_job, fund, priorities


def test_paid_twenty_riflemen_and_natural_small_raid_never_manufacture_heavy_recovery():
    with player(admin=True) as operator, player() as owner:
        # V25 is still source-only. The authored snapshot is injected only at
        # NEW-world creation, with no price/unit/raid/morale overrides.
        with patch('app.worlds.service.load_catalog', return_value=load_catalog('recovery-1')), \
                patch('app.worlds.service.secrets.randbits', return_value=46):
            created = admin_command(operator, '/worlds', {'name': 'Paid natural raid defense',
                'ruleset': 'diplomacy-1', 'mode': 'public', 'speed': 1,
                'reason': 'Verify normal authored city defense and recovery eligibility'})
        assert created.status_code == 201, created.text
        wid = UUID(created.json()['world_id'])
        joined = command(owner, f'/{wid}/join', {'city_name': 'Paid Defensive Hearth', 'faction': 'foundry'})
        assert joined.status_code == 200, joined.text
        cid = UUID(joined.json()['result']['city_id'])
        with sessions.begin() as db:
            clock = db.get(WorldClock, wid)
            clock.game_us, clock.paused = game_time(clock, datetime.now(UTC)), True
        build(owner, wid, 0, 'generator')
        priorities(owner, wid)
        for plot, kind in [(1, 'command_center'), (2, 'coal_mine'), (3, 'housing'),
                (4, 'greenhouse'), (5, 'iron_mine'), (6, 'steelworks'), (9, 'power_plant'),
                (2, 'coal_mine'), (2, 'coal_mine'), (2, 'coal_mine'), (7, 'workshop'),
                (6, 'steelworks'), (5, 'iron_mine'), (8, 'barracks')]:
            build(owner, wid, plot, kind)
        military = owner.get(f'/api/v1/worlds/{wid}/military').json()
        unit_cost = next(row['unit_cost'] for row in military['catalog'] if row['unit'] == 'frost_riflemen')
        fund(owner, wid, {resource: amount*20 for resource, amount in unit_cost.items()})
        priorities(owner, wid, industry=True)
        recruited = command(owner, f'/{wid}/military/recruit', {'plot': 8, 'unit': 'frost_riflemen', 'count': 20})
        assert recruited.status_code == 200, recruited.text
        finish_job(wid, UUID(recruited.json()['result']['job_id']))
        priorities(owner, wid)
        with sessions() as db:
            garrison = db.scalar(select(Army).where(Army.world_id == wid, Army.city_id == cid, Army.kind == 'garrison'))
            assert db.get(UnitStack, (wid, garrison.id, 'frost_riflemen')).count == 20
            ready = db.get(WorldClock, wid).game_us
        battle_id = None
        for _ in range(12):
            with sessions() as db:
                raid = db.scalar(select(Raid).where(Raid.world_id == wid, Raid.city_id == cid, Raid.phase != 'completed'))
                rid, due = raid.id, raid.due_us
                now = db.get(WorldClock, wid).game_us
            tick(wid, max(0, (due-now+999999)//1000000))
            with sessions() as db:
                raid = db.get(Raid, rid)
                if raid.battle_id is not None and db.get(Battle, raid.battle_id).game_us >= ready:
                    battle_id = raid.battle_id
                    break
        assert battle_id is not None, 'No natural raid battle within bounded actual lifecycle'
        with sessions() as db:
            battle = db.get(Battle, battle_id)
            attackers = battle.snapshot['attacker']['stacks']
            defenders = battle.snapshot['defender']
            assert sum(stack['count'] for stack in attackers) <= 2
            assert all(stack['unit'] == 'frost_riflemen' for stack in attackers)
            assert next(stack['count'] for stack in defenders['stacks'] if stack['unit'] == 'frost_riflemen') == 20
            assert defenders['morale'] >= 250, defenders
            assert battle.result['winner'] == 'defender', battle.result
            assert battle.effects['population_lost'] < 10
            assert db.scalar(select(func.count()).select_from(BattleRecovery).where(BattleRecovery.world_id == wid)) == 0
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid,
                Ledger.reason == 'admin_development_grant')) == 0
            assert db.scalar(select(func.count()).select_from(UnitLedger).where(UnitLedger.world_id == wid,
                UnitLedger.reason.in_(['recovery_boundary_fixture', 'admin_development_grant']))) == 0
        assert owner.get(f'/api/v1/worlds/{wid}/reports/{battle_id}/replay').json()['matches']
        status = owner.get(f'/api/v1/worlds/{wid}/diplomacy/protection').json()
        assert status['kind'] is None
        subprocess.run([sys.executable, '-c',
            f"from uuid import UUID; from app.worker import process_world; process_world(UUID('{wid}'))"],
            check=True, timeout=60)
        assert owner.get(f'/api/v1/worlds/{wid}/diplomacy/protection').json() == status
        print('PAID_NATURAL_RECOVERY_CASE '+json.dumps({'world': str(wid), 'city': str(cid),
            'battle': str(battle_id), 'owner': owner.get('/api/v1/auth/session').json()['email'],
            'recruited': 20, 'recovery_granted': False}, sort_keys=True))
