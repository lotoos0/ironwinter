"""Paid two-player field support; only explicit damage to an already paid track.

Source v22 remains unselectable until acceptance. Its authored snapshot is
injected only at creation; no cheaper rules, moved cities, observations,
research, resources, units or accepted supply amounts are fabricated.
"""
import json
import subprocess
import sys
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.cities.models import Ledger
from app.content import load_catalog
from app.database import sessions
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import stock_state
from app.exploration.missions import Mission
from app.exploration.models import CityPosition
from app.logistics.disruption import waiting_since
from app.logistics.models import RailTrack
from app.logistics.supply_models import SupplyDelivery
from app.military.models import Army
from app.worlds.models import World, WorldClock
from tests.test_city import command, player
from tests.test_market_api import setup, tick, view
from tests.test_rail_intercity import build, finish, finish_job, fund, priorities, recruit_army


@pytest.mark.parametrize('revoked', [False, True])
def test_normal_two_ordinary_players_discover_recruit_supply_waiting_train_and_repair(revoked):
    with player(admin=True) as operator, player() as owner, player() as supplier:
        # Explicit source-only selection fixture, never normal operator evidence.
        with patch('app.worlds.service.load_catalog', return_value=load_catalog('friendly-supply-1')):
            wid = setup(operator, owner, supplier, posts=False, ruleset='field-supply-1')
        cid, sid = UUID(view(owner, wid)['city_id']), UUID(view(supplier, wid)['city_id'])
        for client in [owner, supplier]:
            build(client, wid, 0, 'generator')
            priorities(client, wid)
            for plot, kind in [(1, 'command_center'), (2, 'coal_mine'), (3, 'housing'),
                    (4, 'greenhouse'), (5, 'iron_mine'), (6, 'steelworks'), (9, 'power_plant'),
                    (2, 'coal_mine'), (2, 'coal_mine'), (2, 'coal_mine'), (7, 'workshop'),
                    (6, 'steelworks'), (5, 'iron_mine'), (1, 'command_center'), (10, 'vehicle_factory')]:
                build(client, wid, plot, kind)
        build(owner, wid, 8, 'railway_station')
        with sessions() as db:
            positions = {identifier: (db.get(CityPosition, (wid, identifier)).x,
                db.get(CityPosition, (wid, identifier)).y) for identifier in [cid, sid]}
            assert sum(abs(a-b) for a, b in zip(positions[cid], positions[sid])) >= 10
        scouts, route = {}, None
        for client, identifier, other in [(owner, cid, sid), (supplier, sid, cid)]:
            aid = recruit_army(client, wid, identifier, 10, 'supply_crawler')
            sent = command(client, f'/{wid}/missions/scout', {'army_id': aid,
                'x': positions[other][0], 'y': positions[other][1]})
            assert sent.status_code == 200, sent.text
            mid = UUID(sent.json()['result']['mission_id'])
            if identifier == cid:
                with sessions() as db:
                    plan = decode(db.get(Mission, mid))
                    route = plan.points[:plan.turn_index+1]
            finish(wid, mid)
            scouts[identifier] = aid
            contacts = client.get(f'/api/v1/worlds/{wid}/rail/contacts')
            assert contacts.status_code == 200 and any(c['city_id'] == str(other) for c in contacts.json())
        assert route and len(route) > 9
        points = [{'x': x, 'y': y} for x, y in route[:9]]
        train = recruit_army(owner, wid, cid, 10, 'freight_train')
        courier = scouts[sid]  # The actually trained, scouted and returned crawler.
        rail_body = {'plot': 8, 'points': points}
        quoted = owner.post(f'/api/v1/worlds/{wid}/rail/build-quote', json=rail_body)
        assert quoted.status_code == 200, quoted.text
        fund(owner, wid, quoted.json()['cost'])
        laid = command(owner, f'/{wid}/rail/build', rail_body)
        assert laid.status_code == 200, laid.text
        finish_job(wid, UUID(laid.json()['result']['job_id']))
        sent = command(owner, f'/{wid}/missions/scout', {'army_id': train, **points[-1]})
        assert sent.status_code == 200, sent.text
        target = UUID(sent.json()['result']['mission_id'])
        with sessions.begin() as db:
            mission = db.get(Mission, target)
            edge = db.scalar(select(RailTrack).where(RailTrack.world_id == wid,
                RailTrack.a_x == min(points[-2]['x'], points[-1]['x']),
                RailTrack.a_y == min(points[-2]['y'], points[-1]['y']),
                RailTrack.b_x == max(points[-2]['x'], points[-1]['x']),
                RailTrack.b_y == max(points[-2]['y'], points[-1]['y'])))
            assert edge is not None
            # Sole synthetic gameplay boundary, after actual paid commissioning.
            edge.condition = 499
            edge_id = edge.id
            until = mission.started_us+sum(decode(mission).durations_us[:8])
            now = db.get(WorldClock, wid).game_us
        tick(wid, (until-now+999999)//1000000)
        with sessions() as db:
            mission = db.get(Mission, target)
            assert mission.step == 7 and waiting_since(mission) is not None
        goods = {'food': 1000, 'fuel': 10000}
        params = {'army_id': courier, 'recipient_id': str(target), 'goods': json.dumps(goods)}
        assert supplier.get(f'/api/v1/worlds/{wid}/missions/supply-quote', params=params).status_code == 404
        key = uuid4()
        consent = {'recipient_id': str(target), 'beneficiary_city_id': str(sid), 'allowed': True}
        granted = command(owner, f'/{wid}/supply/permissions', consent, key)
        assert granted.status_code == 200, granted.text
        assert command(owner, f'/{wid}/supply/permissions', consent, key).json() == granted.json()
        permit_id = UUID(granted.json()['result']['permission_id'])
        shared = supplier.get(f'/api/v1/worlds/{wid}/supply/recipients').json()
        assert any(row['recipient_id'] == str(target) for row in shared)
        quote = supplier.get(f'/api/v1/worlds/{wid}/missions/supply-quote', params=params)
        assert quote.status_code == 200, quote.text
        body = {'army_id': courier, 'recipient_id': str(target), 'goods': goods}
        key = uuid4()
        sent = command(supplier, f'/{wid}/missions/supply', body, key)
        assert sent.status_code == 200, sent.text
        assert command(supplier, f'/{wid}/missions/supply', body, key).json() == sent.json()
        mid = UUID(sent.json()['result']['mission_id'])
        assert all(m['id'] != str(target) for m in supplier.get(f'/api/v1/worlds/{wid}/missions').json())
        with sessions() as db:
            receipt = db.get(SupplyDelivery, mid)
            assert receipt.permission_id == permit_id and not receipt.accepted and receipt.outcome == 'pending'
            assert receipt.city_id == sid and receipt.recipient_city_id == cid
            now = db.get(WorldClock, wid).game_us
        if revoked:
            denied = command(owner, f'/{wid}/supply/permissions', {**consent, 'allowed': False})
            assert denied.status_code == 200, denied.text
            assert supplier.get(f'/api/v1/worlds/{wid}/missions/supply-quote', params=params).status_code == 404
            assert not supplier.get(f'/api/v1/worlds/{wid}/supply/recipients').json()
        tick(wid, max(0, (quote.json()['meeting_us']-now)//1000000-1))
        with sessions() as db:
            assert db.get(SupplyDelivery, mid).outcome == 'pending'
        with sessions.begin() as db:
            db.scalar(select(World).where(World.id == wid).with_for_update())
            db.get(WorldClock, wid).game_us = quote.json()['meeting_us']
        code = f"from uuid import UUID; from app.worker import process_world; process_world(UUID('{wid}'))"
        subprocess.run([sys.executable, '-c', code], check=True, timeout=60)
        with sessions() as db:
            receipt, mission = db.get(SupplyDelivery, mid), db.get(Mission, target)
            assert receipt.outcome == ('missed' if revoked else 'delivered'), (receipt.outcome, mission.status, mission.outcome)
            if revoked:
                assert not receipt.accepted
            else:
                assert receipt.accepted.get('food', 0) > 0 and receipt.accepted.get('fuel', 0) > 0
            assert stock_state(mission, decode(mission)).hungry_us > 0
            accepted = dict(receipt.accepted)
        repair_body = {'plot': 8, 'track_ids': [str(edge_id)]}
        repair_quote = owner.post(f'/api/v1/worlds/{wid}/rail/repair-quote', json=repair_body)
        assert repair_quote.status_code == 200, repair_quote.text
        fund(owner, wid, repair_quote.json()['cost'])
        repaired = command(owner, f'/{wid}/rail/repair', repair_body)
        assert repaired.status_code == 200, repaired.text
        finish_job(wid, UUID(repaired.json()['result']['job_id']))
        for _ in range(40):
            with sessions() as db:
                if all(db.get(Mission, identifier).status == 'completed' for identifier in [mid, target]):
                    break
            tick(wid, 300)
        with sessions() as db:
            assert db.get(Mission, mid).status == db.get(Mission, target).status == 'completed'
            assert db.get(Mission, target).outcome != 'destroyed'
            assert db.get(Army, UUID(train)).status == db.get(Army, UUID(courier)).status == 'stationed'
            assert db.get(SupplyDelivery, mid).accepted == accepted
            assert db.get(SupplyDelivery, mid).permission_id == permit_id
            assert db.get(RailTrack, edge_id).condition == 1000
            for resource, loaded in goods.items():
                assert db.get(Mission, mid).delivered.get(resource, 0) == (loaded-accepted.get(resource, 0))*Q
            assert db.scalar(select(func.count()).select_from(Ledger).where(Ledger.world_id == wid,
                Ledger.reason == 'admin_development_grant')) == 0
        print('FRIENDLY_SUPPLY_PAID_CASE '+json.dumps({'world_id': str(wid), 'owner_city_id': str(cid),
            'supplier_city_id': str(sid), 'train': train, 'courier': courier, 'recipient_id': str(target),
            'delivery_id': str(mid), 'permit_id': str(permit_id), 'accepted_milli': accepted,
            'revoked': revoked,
            'owner': owner.get('/api/v1/auth/session').json()['email'],
            'supplier': supplier.get('/api/v1/auth/session').json()['email']}, sort_keys=True))
