"""Ordinary training, scouting and wave orders. Only source, seed and clock are fixtures."""
from uuid import UUID, uuid4

from sqlalchemy import select

from app.database import sessions
from app.diplomacy.alliance_models import AttackWave
from app.diplomacy.attack_models import CityAttack
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.military.models import Army
from app.worlds.models import WorldClock
from tests.test_alliance_service import alliance_catalog
from tests.test_city import command, player
from tests.test_city_attack_progression import new_worker_at, paid_prepared
from tests.test_city_attacks import at
from tests.test_interception_paid_air import finish
from tests.test_rail_intercity import build, fund, priorities, recruit_army
from tests.test_reinforcement_paid_combat import scout
from tests.test_relations_api import act


def test_paid_alliance_waves_use_personal_scouts_and_separate_physical_orders():
    with player(admin=True) as operator, player() as first, player() as defender, player() as second:
        with alliance_catalog():
            wid, a, d, army, _ = paid_prepared(operator, first, defender, ruleset='commander-capture-1')
        joined = command(second, f'/{wid}/join', {'city_name': 'Ice wing', 'faction': 'foundry'})
        assert joined.status_code == 200, joined.text
        b = UUID(joined.json()['result']['city_id'])
        build(second, wid, 0, 'generator')
        priorities(second, wid)
        for plot, kind in [(1, 'command_center'), (2, 'coal_mine'), (3, 'greenhouse'), (5, 'barracks')]:
            build(second, wid, plot, kind)
        wing = recruit_army(second, wid, b, 5, 'frost_riflemen')
        observer = recruit_army(second, wid, b, 5, 'frost_riflemen', name='Forward scout')
        with sessions() as db:
            positions = {p.city_id: (p.x, p.y) for p in db.scalars(select(CityPosition).where(
                CityPosition.world_id == wid))}
            lead_scout = db.scalar(select(Army.id).where(Army.world_id == wid, Army.city_id == a,
                Army.name == 'Paid attack scout'))
            old = list(db.scalars(select(Mission.id).where(Mission.world_id == wid, Mission.status != 'completed')))
        for mid in old:
            finish(wid, mid)
        finish(wid, scout(first, wid, lead_scout, positions[b]))
        root = f'/{wid}/alliances'
        aid = command(first, root, {'name': 'Ice League'}).json()['result']['alliance_id']
        assert command(first, root + '/actions', dict(alliance_id=aid, action='invite',
            target_id=str(b), expected_alliance_revision=1)).status_code == 200
        offer, = second.get('/api/v1/worlds' + root).json()['incoming']
        assert command(second, root + '/actions', dict(alliance_id=aid, action='accept',
            invitation_id=offer['invitation_id'], expected_alliance_revision=2)).status_code == 200
        assert act(defender, wid, a, 'declare_war', 0).status_code == 200
        path = root + '/waves'
        url = '/api/v1/worlds' + path + '?target_city_id=' + str(d)
        assert second.get(url).status_code == 404
        for client in (first, second):
            fund(client, wid, {'food': 20000})
        # Stagger actual scout departures to give both commanders simultaneous sight.
        scouts = []
        x, y = positions[d]
        for client, unit in ((first, lead_scout), (second, observer)):
            quote = client.get(f'/api/v1/worlds/{wid}/missions/quote',
                params={'army_id': str(unit), 'x': x, 'y': y})
            assert quote.status_code == 200, quote.text
            scouts.append((quote.json()['outward_us'], client, unit))
        with sessions() as db:
            meet = db.get_one(WorldClock, wid).game_us + max(s[0] for s in scouts)
        trips = []
        for duration, client, unit in sorted(scouts, key=lambda s: -s[0]):
            at(wid, meet-duration)
            trips.append(scout(client, wid, unit, positions[d]))
        new_worker_at(wid, meet)
        operation = None
        orders = []
        for client, unit in ((first, army), (second, wing)):
            view = client.get(url)
            assert view.status_code == 200, view.text
            assert view.json()['operation_id'] == operation
            assert view.json()['can_join' if operation else 'can_start']
            quote = client.get(f'/api/v1/worlds/{wid}/missions/city-attack-quote',
                params={'army_id': str(unit), 'target_city_id': str(d)})
            assert quote.status_code == 200, quote.text
            q = quote.json()
            body = dict(alliance_id=aid, expected_alliance_revision=3, operation_id=operation,
                        army_id=str(unit), target_city_id=str(d), expected_pair_revision=q['pair_revision'],
                        expected_revision=q['world_revision'], confirm_losses=True)
            key = uuid4()
            sent = command(client, path, body, key)
            assert sent.status_code == 200, sent.text
            assert command(client, path, body, key).json() == sent.json()
            result = sent.json()['result']
            assert result['scheduled_arrival_us'] == meet + q['outward_us']
            operation = result['operation_id']
            orders.append(UUID(result['mission_id']))
        assert len(first.get(url).json()['waves']) == 2
        with sessions() as db:
            rows = list(db.scalars(select(AttackWave).where(AttackWave.world_id == wid)))
            assert len(rows) == 2 and {r.operation_id for r in rows} == {UUID(operation)}
            due = max(r.arrival_us for r in rows)
        new_worker_at(wid, due)
        with sessions() as db:
            attacks = [db.get_one(CityAttack, (wid, mid)) for mid in orders]
            assert [r.city_id for r in attacks] == [a, b]
            assert all(r.target_city_id == d and r.outcome in ('battle', 'blocked') for r in attacks)
            assert any(r.outcome == 'battle' for r in attacks)
        for mid in orders + trips:
            finish(wid, mid)
