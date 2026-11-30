"""Authored rail snapshot, ordinary paid industry/train and real home-connected travel."""
from unittest.mock import patch
from uuid import UUID

from sqlalchemy import select

from app.content import catalog_id, load_catalog
from app.database import sessions
from app.exploration.mission_queue import decode
from app.exploration.missions import Mission
from app.military.models import Army
from app.worlds.models import WorldClock
from tests.test_city import command, player
from tests.test_market_api import setup, tick, view
from tests.test_rail_api import path


def test_authored_station_paid_train_and_connected_roundtrip_without_unit_resource_or_position_fixtures():
    rules = load_catalog('rail-1')
    assert rules.rail.facility == 'railway_station'
    assert catalog_id(load_catalog('market-1')) == 'f9cf1c1566cff72be543c482a43e9e588a8704d98d4115f333b5be43593edf9a'
    with player(admin=True) as operator, player() as owner, player() as peer:
        # Snapshot injection only until the complete rail UI/acceptance permits
        # the explicit preview selector. All authored numerical rules are real.
        with patch('app.worlds.service.load_catalog', return_value=rules):
            wid = setup(operator, owner, peer)
        cid = UUID(view(owner, wid)['city_id'])
        for plot, kind in [(3, 'iron_mine'), (4, 'steelworks'), (5, 'vehicle_factory'), (6, 'railway_station')]:
            for _ in range(32):
                built = command(owner, f'/{wid}/city/construction', {'plot': plot, 'building': kind})
                if built.status_code == 200:
                    break
                assert built.json()['detail'] == 'insufficient_resources', (kind, built.text)
                tick(wid, 1800)
            assert built.status_code == 200, (kind, built.text, view(owner, wid)['balances'])
            tick(wid, 1800 if kind == 'railway_station' else 1200)
        military = owner.get(f'/api/v1/worlds/{wid}/military').json()
        price = next(v['unit_cost'] for v in military['catalog'] if v['unit'] == 'freight_train')
        for _ in range(32):
            balances = view(owner, wid)['balances']
            if all(balances[r] >= amount for r, amount in price.items()):
                break
            tick(wid, 1800)
        else:
            raise AssertionError(('Industry did not fund train', price, balances))
        trained = command(owner, f'/{wid}/military/recruit', {'plot': 5, 'unit': 'freight_train', 'count': 1})
        assert trained.status_code == 200, trained.text
        tick(wid, 7200)
        formed = command(owner, f'/{wid}/armies', {'name': 'Paid rail crew'})
        assert formed.status_code == 200, formed.text
        aid = formed.json()['result']['army_id']
        with sessions() as db:
            garrison = db.scalar(select(Army.id).where(Army.world_id == wid, Army.city_id == cid, Army.kind == 'garrison'))
        moved = command(owner, f'/{wid}/armies/transfer', {'source_id': str(garrison), 'target_id': aid,
            'unit': 'freight_train', 'count': 1})
        assert moved.status_code == 200, moved.text
        points = path(wid, cid)
        target = {'army_id': aid, **points[-1]}
        denied = owner.get(f'/api/v1/worlds/{wid}/missions/quote', params=target)
        assert denied.status_code == 409, denied.text
        built = command(owner, f'/{wid}/rail/build', {'plot': 6, 'points': points})
        assert built.status_code == 200, built.text
        tick(wid, 1800)
        quote = owner.get(f'/api/v1/worlds/{wid}/missions/quote', params=target)
        assert quote.status_code == 200, quote.text
        sent = command(owner, f'/{wid}/missions/scout', target)
        assert sent.status_code == 200, sent.text
        mid = UUID(sent.json()['result']['mission_id'])
        with sessions() as db:
            mission = db.get(Mission, mid)
            plan = decode(mission)
            assert plan.algorithm == 'rail-travel-1'
            assert plan.points[:3] == tuple((p['x'], p['y']) for p in points)
            remaining = mission.started_us + plan.duration_us - db.get(WorldClock, wid).game_us
        tick(wid, (remaining + 999999) // 1000000)
        with sessions() as db:
            assert db.get(Mission, mid).status == 'completed'
            assert db.get(Army, UUID(aid)).status == 'stationed'
