"""Normal paid train/courier progression; one labelled physical track-damage boundary."""
import json
import subprocess
import sys
from unittest.mock import patch
from uuid import UUID, uuid4

from sqlalchemy import func, select

from app.cities.models import Ledger
from app.content import load_catalog
from app.database import sessions
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import stock_state
from app.exploration.missions import Mission
from app.logistics.disruption import waiting_since
from app.logistics.models import RailTrack
from app.logistics.supply_models import SupplyDelivery
from app.military.models import Army
from app.worlds.models import World, WorldClock
from tests.test_city import command, player
from tests.test_market_api import setup, tick, view
from tests.test_rail_api import path
from tests.test_rail_intercity import build, finish_job, fund, priorities, recruit_army


def test_normal_paid_train_and_courier_supply_real_waiting_shortage_then_return_after_paid_repair():
    with player(admin=True) as operator, player() as owner, player() as peer:
        # Source selector is not activated yet. The real authored v21 snapshot
        # is injected only at isolated creation, without cheaper prices/rules.
        with patch('app.worlds.service.load_catalog', return_value=load_catalog('field-supply-1')):
            wid = setup(operator, owner, peer, posts=False, ruleset='rail-1')
        cid = UUID(view(owner, wid)['city_id'])
        build(owner, wid, 0, 'generator')
        priorities(owner, wid)
        for plot, kind in [(1, 'command_center'), (2, 'coal_mine'), (3, 'housing'),
                           (4, 'greenhouse'), (5, 'iron_mine'), (6, 'steelworks'),
                           (9, 'power_plant'), (2, 'coal_mine'), (2, 'coal_mine'),
                           (2, 'coal_mine'), (7, 'workshop'), (6, 'steelworks'),
                           (5, 'iron_mine'), (1, 'command_center'), (10, 'vehicle_factory'),
                           (8, 'railway_station')]:
            build(owner, wid, plot, kind)
        train = recruit_army(owner, wid, cid, 10, 'freight_train')
        courier = recruit_army(owner, wid, cid, 10, 'supply_crawler')
        points = path(wid, cid)
        body = {'plot': 8, 'points': points}
        quoted = owner.post(f'/api/v1/worlds/{wid}/rail/build-quote', json=body)
        assert quoted.status_code == 200, quoted.text
        fund(owner, wid, quoted.json()['cost'])
        laid = command(owner, f'/{wid}/rail/build', body)
        assert laid.status_code == 200, laid.text
        tick(wid, 1800)
        finish_job(wid, UUID(laid.json()['result']['job_id']))
        sent = command(owner, f'/{wid}/missions/scout', {'army_id': train, **points[-1]})
        assert sent.status_code == 200, sent.text
        target_id = UUID(sent.json()['result']['mission_id'])
        with sessions.begin() as db:
            target = db.get(Mission, target_id)
            assert target.step == 0
            edge = db.scalar(select(RailTrack).where(RailTrack.world_id == wid,
                RailTrack.a_x == min(points[1]['x'], points[2]['x']),
                RailTrack.b_x == max(points[1]['x'], points[2]['x'])))
            # Only synthetic gameplay boundary: physical track damage during
            # actual travel. No stocks/units/positions/research are fabricated.
            edge.condition = 499
            edge_id = edge.id
            until = target.started_us+sum(decode(target).durations_us[:2])
            now = db.get(WorldClock, wid).game_us
        tick(wid, (until-now+999999)//1000000)
        with sessions() as db:
            target = db.get(Mission, target_id)
            assert target.step == 1 and waiting_since(target) is not None
        goods = {'food': 1000, 'fuel': 10000}
        params = {'army_id': courier, 'recipient_id': str(target_id), 'goods': json.dumps(goods)}
        assert peer.get(f'/api/v1/worlds/{wid}/missions/supply-quote', params=params).status_code == 404
        quote = owner.get(f'/api/v1/worlds/{wid}/missions/supply-quote', params=params)
        assert quote.status_code == 200, quote.text
        key = uuid4()
        body = {'army_id': courier, 'recipient_id': str(target_id), 'goods': goods}
        sent = command(owner, f'/{wid}/missions/supply', body, key)
        assert sent.status_code == 200, sent.text
        assert command(owner, f'/{wid}/missions/supply', body, key).json() == sent.json()
        mid = UUID(sent.json()['result']['mission_id'])
        with sessions() as db:
            now = db.get(WorldClock, wid).game_us
        tick(wid, max(0, (quote.json()['meeting_us']-now)//1000000-1))
        with sessions() as db:
            assert db.get(SupplyDelivery, mid).outcome == 'pending'
        # Restart evidence: no already-live browser/API or worker session. A new
        # Python process consumes the exact durable queue and saved inventories.
        with sessions.begin() as db:
            db.scalar(select(World).where(World.id == wid).with_for_update())
            db.get(WorldClock, wid).game_us = quote.json()['meeting_us']
        code = f"from uuid import UUID; from app.worker import process_world; process_world(UUID('{wid}'))"
        subprocess.run([sys.executable, '-c', code], check=True, timeout=60)
        with sessions() as db:
            receipt, target = db.get(SupplyDelivery, mid), db.get(Mission, target_id)
            assert receipt.outcome == 'delivered'
            assert receipt.accepted['food'] > 0 and receipt.accepted['fuel'] > 0
            assert target.supplies['food'] > 0 and target.supplies['fuel'] > 0
            assert stock_state(target, decode(target)).hungry_us > 0
            accepted = dict(receipt.accepted)
        repair_body = {'plot': 8, 'track_ids': [str(edge_id)]}
        repair_quote = owner.post(f'/api/v1/worlds/{wid}/rail/repair-quote', json=repair_body)
        assert repair_quote.status_code == 200, repair_quote.text
        fund(owner, wid, repair_quote.json()['cost'])
        repaired = command(owner, f'/{wid}/rail/repair', repair_body)
        assert repaired.status_code == 200, repaired.text
        tick(wid, 2400)
        finish_job(wid, UUID(repaired.json()['result']['job_id']))
        for _ in range(12):
            with sessions() as db:
                if all(db.get(Mission, identifier).status == 'completed' for identifier in [mid, target_id]):
                    break
            tick(wid, 300)
        with sessions() as db:
            assert db.get(Mission, mid).status == db.get(Mission, target_id).status == 'completed'
            assert db.get(Army, UUID(train)).status == db.get(Army, UUID(courier)).status == 'stationed'
            assert db.get(SupplyDelivery, mid).accepted == accepted
            assert db.get(RailTrack, edge_id).condition == 1000
            assert db.scalar(select(func.count()).select_from(Ledger).where(
                Ledger.world_id == wid, Ledger.reason == 'admin_development_grant')) == 0
        print('FIELD_SUPPLY_PAID_CASE '+json.dumps({'world_id': str(wid), 'city_id': str(cid),
            'train': train, 'courier': courier, 'recipient_id': str(target_id), 'delivery_id': str(mid),
            'accepted_milli': accepted}, sort_keys=True))
