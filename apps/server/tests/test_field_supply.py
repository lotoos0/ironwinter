"""Physical meeting time, bounded planning and exact field-inventory conservation."""
from dataclasses import replace

import pytest
from pydantic import ValidationError

from app.combat.engine import Stack
from app.content import load_catalog
from app.economy.engine import INVENTORY_DENOMINATOR as Q
from app.exploration.travel import initial_supplies, plan_rendezvous, plan_return, plan_travel
from app.logistics.supply import Arrival, FieldSupplyRules, exchange, rendezvous
from app.weather.engine import HOUR_US


def rules():
    return FieldSupplyRules(algorithm='field-supply-1', maximum_rendezvous_steps=16,
        maximum_wait_seconds=3600, maximum_goods_milli=1000000)


def journey():
    catalog = load_catalog('rail-1')
    assert catalog.exploration and catalog.military
    target = plan_travel(46, catalog.exploration, catalog.military,
        (Stack('target', 'frost_riflemen', 1),), (18, 18), (23, 18), 0)
    arrivals = [Arrival(step, target.points[step], sum(target.durations_us[:step]))
        for step in range(1, target.turn_index+1)]

    def courier(point, at_us, maximum_wait_us):
        return plan_rendezvous(46, catalog.exploration, catalog.military,
            (Stack('courier', 'scout_balloon', 1),), (18, 18), point, 0, at_us,
            maximum_wait_us=maximum_wait_us)

    return catalog, arrivals, courier


def test_faster_paid_aircraft_meets_ground_army_on_a_real_future_tile():
    catalog, arrivals, courier = journey()
    meeting = rendezvous(rules(), arrivals, 0, {'food': 100, 'fuel': 200}, courier)
    assert meeting.recipient == arrivals[0]
    plan = meeting.courier
    assert plan.points[plan.turn_index] == meeting.recipient.point
    assert sum(plan.durations_us[:plan.turn_index]) == meeting.recipient.at_us
    assert plan.points[0] == plan.points[-1] == (18, 18)
    supplies = initial_supplies(plan)
    assert supplies['food'] > 0 and supplies['fuel'] > 0
    natural = plan_travel(46, catalog.exploration, catalog.military,
        (Stack('courier', 'scout_balloon', 1),), (18, 18), meeting.recipient.point, 0)
    assert plan.durations_us[0] > natural.durations_us[0]
    assert plan.duration_us > natural.duration_us
    assert all(abs(a[0]-b[0])+abs(a[1]-b[1]) == 1 for a, b in zip(plan.points, plan.points[1:]))


def test_approach_wait_is_paid_and_zero_wait_preserves_existing_plan_exactly():
    catalog, _, _ = journey()
    units = (Stack('courier', 'scout_balloon', 1),)
    natural = plan_travel(46, catalog.exploration, catalog.military, units, (18, 18), (20, 18), 0)
    arrival = sum(natural.durations_us[:natural.turn_index])
    same = plan_rendezvous(46, catalog.exploration, catalog.military, units,
        (18, 18), (20, 18), 0, arrival, maximum_wait_us=0)
    assert same == natural
    waiting = plan_rendezvous(46, catalog.exploration, catalog.military, units,
        (18, 18), (20, 18), 0, arrival+HOUR_US, maximum_wait_us=HOUR_US)
    assert waiting.costs['fuel'] >= natural.costs['fuel'] + 1000
    assert waiting.costs['food'] >= natural.costs['food'] + 300
    assert sum(waiting.durations_us[:waiting.turn_index]) == arrival+HOUR_US
    assert waiting.points == natural.points
    actual_return = plan_return(46, catalog.exploration, catalog.military, units,
        (20, 18), (18, 18), arrival+HOUR_US)
    assert waiting.durations_us[waiting.turn_index:] == actual_return.durations_us
    with pytest.raises(ValueError, match='unreachable'):
        plan_rendezvous(46, catalog.exploration, catalog.military, units,
            (18, 18), (20, 18), 0, arrival-1, maximum_wait_us=HOUR_US)
    with pytest.raises(ValueError, match='wait_limit'):
        plan_rendezvous(46, catalog.exploration, catalog.military, units,
            (18, 18), (20, 18), 0, arrival+HOUR_US+1, maximum_wait_us=HOUR_US)


def test_rail_supply_meeting_keeps_physical_track_route_and_real_return_time():
    catalog, _, _ = journey()
    units = (Stack('courier', 'freight_train', 1),)
    tracks = ((18, 18), (19, 18), (19, 19))
    natural = plan_travel(46, catalog.exploration, catalog.military, units,
        tracks[0], tracks[-1], 0, rail_path=tracks)
    meeting = sum(natural.durations_us[:natural.turn_index])+HOUR_US
    planned = plan_rendezvous(46, catalog.exploration, catalog.military, units,
        tracks[0], tracks[-1], 0, meeting, maximum_wait_us=HOUR_US, rail_path=tracks)
    assert planned.algorithm == 'rail-travel-1'
    assert planned.points == (*tracks, *reversed(tracks[:-1]))
    assert sum(planned.durations_us[:planned.turn_index]) == meeting
    assert planned.costs['fuel'] >= natural.costs['fuel']+natural.fuel_per_hour
    with pytest.raises(ValueError, match='rail_requires_tracks'):
        plan_rendezvous(46, catalog.exploration, catalog.military, units,
            tracks[0], tracks[-1], 0, meeting, maximum_wait_us=HOUR_US)


def test_rendezvous_work_bound_does_not_consume_unbounded_candidate_stream():
    _, arrivals, courier = journey()
    inspected = []

    def unreachable(point, at_us, maximum_wait_us):
        inspected.append(point)
        raise ValueError('rendezvous_unreachable')

    with pytest.raises(ValueError, match='no_rendezvous'):
        rendezvous(rules().model_copy(update={'maximum_rendezvous_steps': 2}), arrivals,
            0, {'food': 1}, unreachable)
    assert len(inspected) == 2
    with pytest.raises(ValueError, match='no_rendezvous'):
        rendezvous(rules(), arrivals, 0, {'food': 15000}, courier)
    with pytest.raises(ValueError, match='chronological'):
        rendezvous(rules(), list(reversed(arrivals)), 0, {'food': 1}, unreachable)


def test_unexpected_route_failure_is_not_hidden_as_a_missed_meeting():
    _, arrivals, _ = journey()

    def broken(point, at_us, maximum_wait_us):
        raise ValueError('corrupted immutable route')

    with pytest.raises(ValueError, match='corrupted'):
        rendezvous(rules(), arrivals, 0, {'food': 1}, broken)


def test_wrong_meeting_timestamp_is_rejected():
    _, arrivals, courier = journey()

    def wrong_time(point, at_us, maximum_wait_us):
        plan = courier(point, at_us, maximum_wait_us)
        return replace(plan, durations_us=(plan.durations_us[0]+1, *plan.durations_us[1:]))

    with pytest.raises(ValueError, match='fixed meeting'):
        rendezvous(rules(), arrivals, 0, {'food': 1}, wrong_time)


def test_partial_exchange_preserves_fractional_stock_and_returns_unaccepted_goods():
    goods, supplies = {'food': 3, 'fuel': 5}, {'food': Q//3, 'fuel': Q//7}
    original = {r: goods[r]*Q+supplies[r] for r in goods}
    accepted = exchange(goods, supplies, capacity_milli=10, occupied_milli=5)
    assert accepted == {'food': 3, 'fuel': 1}
    assert goods == {'food': 0, 'fuel': 4}
    assert sum(supplies.values())+5*Q <= 10*Q
    assert {r: goods[r]*Q+supplies[r] for r in goods} == original
    assert supplies['food'] % Q == Q//3 and supplies['fuel'] % Q == Q//7


def test_full_receiver_or_equipment_cargo_never_displaces_existing_goods():
    goods, supplies = {'food': 10, 'fuel': 10}, {'food': Q, 'fuel': Q}
    assert exchange(goods, supplies, 12, 10) == {'food': 0, 'fuel': 0}
    assert goods == {'food': 10, 'fuel': 10} and supplies == {'food': Q, 'fuel': Q}
    with pytest.raises(ValueError, match='exceeds capacity'):
        exchange(goods, supplies, 11, 10)
    assert goods == {'food': 10, 'fuel': 10} and supplies == {'food': Q, 'fuel': Q}


@pytest.mark.parametrize('goods', [{}, {'steel': 1}, {'food': True}, {'fuel': -1}, {'food': 0}, {'food': 1000000001}])
def test_invalid_goods_fail_before_either_inventory_changes(goods):
    original, supplies = dict(goods), {'food': 0, 'fuel': 0}
    with pytest.raises(ValueError):
        exchange(goods, supplies, 1000000002, 0)
    assert goods == original and supplies == {'food': 0, 'fuel': 0}


def test_strict_rules_and_arrivals_reject_boolean_and_out_of_world_values():
    for data in [{'maximum_wait_seconds': True}, {'maximum_rendezvous_steps': 0}, {'algorithm': 'free-supplies'}]:
        with pytest.raises(ValidationError):
            FieldSupplyRules.model_validate({**rules().model_dump(), **data})
    for point in [(True, 1), (256, 1), (-1, 0)]:
        with pytest.raises(ValueError):
            Arrival(1, point, 10)
