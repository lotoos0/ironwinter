"""Explicit occupied-cargo and cross-world adversarial boundaries, not acquisition evidence."""
import copy
import json
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.cities.models import Balance, City
from app.commanders.loot import EquipmentCargo
from app.commanders.loot_persistence import carried_bulk, read, write
from app.database import sessions
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.economy.kernel import replan_city
from app.exploration.mission_queue import decode
from app.exploration.mission_stock import stock_state
from app.exploration.missions import Mission
from app.logistics.supply_models import SupplyDelivery
from app.logistics.supply_schemas import DispatchSupply
from app.npc.timeline import settle_events
from app.worlds.models import World, WorldClock
from app.worlds.service import world_catalog
from tests.test_city import command, player
from tests.test_field_supply_service import advance_to, empty_target_rations, send, setup


@pytest.mark.parametrize('personnel,equipment,space', [(0, 0, 37), (4, 1, 37), (4, 1, 0)])
def test_actual_handover_preserves_equipment_personnel_and_existing_goods(personnel, equipment, space):
    with player(admin=True) as operator, player() as owner, player() as peer:
        wid, cid, owner_id, target_id, courier = setup(operator, owner, peer, target_unit='supply_crawler')
        empty_target_rations(target_id)
        with sessions.begin() as db:
            world = db.scalar(select(World).where(World.id == wid).with_for_update())
            city, catalog = db.get(City, cid), world_catalog(db, world)
            target = db.get(Mission, target_id)
            # Labelled crew/equipment boundary. The actual recipient event must
            # refresh capacity and ration demand before the courier arrives.
            target.personnel = personnel
            if equipment:
                write(target, EquipmentCargo(carried={'field_rifle': equipment}))
            replan_city(db, world, city, catalog)
        mid = send(wid, owner_id, DispatchSupply(army_id=courier, recipient_id=target_id, goods={'food': 1000}))
        with sessions.begin() as db:
            world = db.scalar(select(World).where(World.id == wid).with_for_update())
            catalog = world_catalog(db, world)
            row = db.get(SupplyDelivery, mid)
            db.get(WorldClock, wid).game_us = row.meeting_us
            for _ in range(256):
                target = db.get(Mission, target_id)
                if target.settled_us == row.meeting_us:
                    break
                settle_events(db, world, catalog, row.meeting_us, event_limit=1)
            else:
                raise AssertionError('Recipient boundary did not settle')
            assert row.outcome == 'pending' and target.step == row.recipient_step
            stock = stock_state(target, decode(target))
            expected_capacity = decode(target).modifiers.cargo(catalog.military.units['supply_crawler'].cargo*1000)
            expected_capacity -= personnel*catalog.outposts.crew_bulk_milli
            assert stock.cargo_milli == expected_capacity
            # Fill actual nonprovision cargo immediately before handover. This
            # isolates the capacity boundary without editing accepted amounts.
            equipment_bulk = carried_bulk(target, catalog)
            occupied = (stock.cargo_milli*Q-sum(target.supplies.values())-equipment_bulk*Q-space*Q)//Q
            assert occupied > 0
            target.loot = {'steel': occupied}
            fuel = target.supplies['fuel']
        advance_to(wid, row.meeting_us)
        with sessions() as db:
            row, target = db.get(SupplyDelivery, mid), db.get(Mission, target_id)
            assert row.accepted == ({'food': space} if space else {})
            assert row.outcome == ('delivered' if space else 'full')
            assert target.personnel == personnel and target.lost_personnel == 0
            assert read(target).carried == ({'field_rifle': equipment} if equipment else {})
            assert target.loot == {'steel': occupied}
            assert target.supplies == {'food': space*Q, 'fuel': fuel}
            stock = stock_state(target, decode(target))
            assert sum(target.supplies.values())+(occupied+carried_bulk(target, catalog))*Q <= stock.cargo_milli*Q
            courier_mission = db.get(Mission, mid)
            home = courier_mission.started_us+decode(courier_mission).duration_us
        advance_to(wid, home)
        with sessions() as db:
            assert db.get(Mission, mid).delivered['food'] == (1000-space)*Q


def test_same_account_cannot_send_recipient_or_courier_between_worlds():
    with player(admin=True) as operator, player() as owner, player() as peer:
        first = setup(operator, owner, peer)
        second = setup(operator, owner, peer)
        wid, cid, owner_id, target, courier = first
        other_wid, other_cid, _, other_target, other_courier = second
        with sessions() as db:
            before = list(db.execute(select(Balance.world_id, Balance.city_id, Balance.resource, Balance.amount, Balance.residual)
                .where(Balance.world_id.in_([wid, other_wid])).order_by(Balance.world_id, Balance.city_id, Balance.resource)).all())
        for recipient_id, army_id, detail in [(other_target, courier, 'mission_not_found'),
                                              (target, other_courier, 'army_not_found')]:
            body = {'recipient_id': str(recipient_id), 'army_id': str(army_id), 'goods': {'food': 1000}}
            quote = owner.get(f'/api/v1/worlds/{wid}/missions/supply-quote',
                params={**body, 'goods': json.dumps(body['goods'])})
            assert quote.status_code == 404 and quote.json()['detail'] == detail
            sent = command(owner, f'/{wid}/missions/supply', body)
            assert sent.status_code == 404 and sent.json()['detail'] == detail
        with sessions() as db:
            after = list(db.execute(select(Balance.world_id, Balance.city_id, Balance.resource, Balance.amount, Balance.residual)
                .where(Balance.world_id.in_([wid, other_wid])).order_by(Balance.world_id, Balance.city_id, Balance.resource)).all())
            assert after == before
            assert not list(db.scalars(select(SupplyDelivery).where(SupplyDelivery.world_id.in_([wid, other_wid]))))


@pytest.mark.parametrize('wrong_link', ['recipient', 'courier'])
def test_database_foreign_keys_reject_cross_world_supply_links(wrong_link):
    with player(admin=True) as operator, player() as owner, player() as peer:
        wid, cid, owner_id, target, courier = setup(operator, owner, peer)
        other_wid, other_cid, _, other_target, _ = setup(operator, owner, peer)
        mid = send(wid, owner_id, DispatchSupply(army_id=courier, recipient_id=target, goods={'food': 1000}))
        with pytest.raises(IntegrityError) as rejected:
            with sessions.begin() as db:
                source = db.get(Mission, mid)
                # Rolled-back structural DB fixture, not a game-created army or
                # a second active mission. No invalid row survives the failure.
                values = {column.name: copy.deepcopy(getattr(source, column.name)) for column in Mission.__table__.columns}
                values.update(id=uuid4(), status='completed')
                clone = Mission(**values)
                db.add(clone)
                db.flush()
                original = db.get(SupplyDelivery, mid)
                values = {column.name: copy.deepcopy(getattr(original, column.name))
                    for column in SupplyDelivery.__table__.columns}
                values.update(mission_id=clone.id, recipient_id=other_target, recipient_city_id=other_cid)
                # Preserve the same-owner/no-permit invariant so this fixture
                # reaches the intended native mission FK, not the scope CHECK.
                values['recipient_city_id'] = cid
                if wrong_link == 'courier':
                    values['world_id'] = other_wid
                    values['city_id'] = values['recipient_city_id'] = other_cid
                db.add(SupplyDelivery(**values))
                db.flush()
        assert rejected.value.orig.sqlstate == '23503'
        constraint = rejected.value.orig.diag.constraint_name
        assert ('recipient' in constraint) if wrong_link == 'recipient' else ('mission_id' in constraint)
