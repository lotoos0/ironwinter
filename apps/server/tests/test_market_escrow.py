"""Conservation and adversarial boundaries for actual trade accounting."""
from dataclasses import replace
import random
from uuid import uuid4

import pytest

from app.market.escrow import Delivery, Escrow, Settlement, claim, finalize, quote


@pytest.mark.parametrize('carried,accepted,paid,refund,returning,lost', [
    (10000, 10000, 7500, 0, 0, 0),
    (6000, 6000, 4500, 3000, 0, 4000),
    (6000, 2500, 1875, 5625, 3500, 4000),
    (10000, 0, 0, 7500, 10000, 0),
    (0, 0, 0, 7500, 0, 10000),
])
def test_delivery_payment_tracks_real_accepted_goods_and_distinguishes_return_from_loss(
    carried, accepted, paid, refund, returning, lost,
):
    original = Escrow(10000, quote(10000, 750), 100)
    delivery = Delivery(10000, carried, accepted)
    result, changed = finalize(original, delivery, uuid4(), 200)
    assert changed and original.settlement is None
    assert delivery.returning_milli == returning and delivery.lost_milli == lost
    assert accepted + returning + lost == original.quantity_milli
    assert result.settlement.seller_credits_milli == paid
    assert result.settlement.buyer_refund_milli == refund
    assert result.held_milli == paid + refund == original.payment_milli


def test_price_ceiling_and_partial_payment_floor_have_no_money_creation():
    assert quote(1, 1) == 1
    assert quote(1000, 123) == 123
    assert quote(1001, 123) == 124
    assert quote(10**9, 10**9) == 10**15
    escrow, _ = finalize(Escrow(3, quote(3, 333), 0), Delivery(3, 2, 1), uuid4(), 1)
    assert escrow.settlement.seller_credits_milli == 0
    assert escrow.settlement.buyer_refund_milli == 1


def test_full_storage_retains_claims_and_duplicate_delivery_cannot_recredit_them():
    delivery, receipt = Delivery(10000, 8000, 6000), uuid4()
    escrow, _ = finalize(Escrow(10000, 7500, 0), delivery, receipt, 100)
    unchanged, amount = claim(escrow, 'buyer', 0)
    assert unchanged == escrow and amount == 0 and escrow.held_milli == 7500
    escrow, seller = claim(escrow, 'seller', 1000)
    escrow, buyer = claim(escrow, 'buyer', 500)
    assert seller == 1000 and buyer == 500 and escrow.held_milli == 6000
    replay, changed = finalize(escrow, delivery, receipt, 100)
    assert replay is escrow and not changed
    escrow, seller_rest = claim(escrow, 'seller', 10**15)
    escrow, buyer_rest = claim(escrow, 'buyer', 10**15)
    assert seller + seller_rest == 4500 and buyer + buyer_rest == 3000
    assert escrow.held_milli == 0
    assert claim(escrow, 'buyer', 10**15) == (escrow, 0)
    assert claim(escrow, 'seller', 10**15) == (escrow, 0)
    assert finalize(escrow, delivery, receipt, 100) == (escrow, False)
    for changed_receipt, changed_time, changed_delivery in [
        (uuid4(), 100, delivery), (receipt, 101, delivery), (receipt, 100, Delivery(10000, 8000, 5000)),
    ]:
        with pytest.raises(ValueError):
            finalize(escrow, changed_delivery, changed_receipt, changed_time)
    assert escrow.held_milli == 0


def test_seeded_quantity_price_loss_and_storage_sweep_conserves_every_integer():
    randomizer = random.Random(46)
    for _ in range(2000):
        quantity, price = randomizer.randint(1, 10**9), randomizer.randint(1, 10**9)
        payment = quote(quantity, price)
        carried = randomizer.randint(0, quantity)
        accepted = randomizer.randint(0, carried)
        delivery = Delivery(quantity, carried, accepted)
        escrow, _ = finalize(Escrow(quantity, payment, 10), delivery, uuid4(), 20)
        total = 0
        for beneficiary in ['seller', 'buyer', 'seller', 'buyer']:
            escrow, amount = claim(escrow, beneficiary, randomizer.randint(0, payment))
            total += amount
            assert escrow.held_milli + total == payment
        for beneficiary in ['seller', 'buyer']:
            escrow, amount = claim(escrow, beneficiary, 10**15)
            total += amount
        assert total == payment and escrow.held_milli == 0
        assert accepted + delivery.returning_milli + delivery.lost_milli == quantity


@pytest.mark.parametrize('quantity,price', [(0, 1), (-1, 1), (True, 1), (1, False),
    (1.0, 1), (1, 0), (1, -1), (10**9 + 1, 1), (1, 10**9 + 1)])
def test_invalid_quote_does_not_reserve_money(quantity, price):
    with pytest.raises(ValueError):
        quote(quantity, price)


def test_forged_outcomes_timestamps_claims_and_unsettled_withdrawal_are_rejected():
    original = Escrow(100, 500, 10)
    for carried, accepted in [(101, 0), (100, 101), (-1, 0), (0, -1), (True, 0), (100, 1.0)]:
        with pytest.raises(ValueError):
            Delivery(100, carried, accepted)
    with pytest.raises(ValueError):
        claim(original, 'seller', 500)
    with pytest.raises(ValueError):
        finalize(original, Delivery(100, 100, 50), uuid4(), 9)
    with pytest.raises(ValueError):
        finalize(original, Delivery(200, 100, 50), uuid4(), 20)
    with pytest.raises(ValueError):
        replace(original, seller_claimed_milli=1)
    forged = Settlement(uuid4(), 20, Delivery(100, 100, 50), 499, 1)
    with pytest.raises(ValueError):
        replace(original, settlement=forged)
    settled, _ = finalize(original, Delivery(100, 100, 50), uuid4(), 20)
    for beneficiary, room in [('stranger', 1), ('seller', -1), ('buyer', True), ('buyer', 1.5)]:
        with pytest.raises(ValueError):
            claim(settled, beneficiary, room)
    assert original.settlement is None and original.held_milli == 500
