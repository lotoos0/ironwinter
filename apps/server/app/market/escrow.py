"""Integer trade accounting; persistence owns authorization and atomic receipts.

Amounts are milli-resources/milli-credits. Quoted prices are milli-credits per
whole resource unit. Only actual accepted goods earn payment; carried goods
that cannot be unloaded must return physically. Claims stay in escrow until
the beneficiary has storage room. No clock, database or human input dependency.
"""
from dataclasses import dataclass, replace
from typing import Literal
from uuid import UUID

SCALE = 1000
MAX_QUANTITY = 10**9
MAX_UNIT_PRICE = 10**9
MAX_PAYMENT = MAX_QUANTITY * MAX_UNIT_PRICE // SCALE


def integer(value: int, minimum: int, maximum: int) -> bool:
    return type(value) is int and minimum <= value <= maximum


def quote(quantity_milli: int, unit_price_milli: int) -> int:
    """Reserve the ceiling once per accepted order, never a floating-point price."""
    if (not integer(quantity_milli, 1, MAX_QUANTITY)
            or not integer(unit_price_milli, 1, MAX_UNIT_PRICE)):
        raise ValueError('Invalid trade quantity or price')
    return (quantity_milli * unit_price_milli + SCALE - 1) // SCALE


@dataclass(frozen=True)
class Delivery:
    quantity_milli: int
    carried_milli: int
    accepted_milli: int

    def __post_init__(self) -> None:
        if (not integer(self.quantity_milli, 1, MAX_QUANTITY)
                or not integer(self.carried_milli, 0, self.quantity_milli)
                or not integer(self.accepted_milli, 0, self.carried_milli)):
            raise ValueError('Invalid physical trade delivery')

    @property
    def lost_milli(self) -> int:
        return self.quantity_milli - self.carried_milli

    @property
    def returning_milli(self) -> int:
        return self.carried_milli - self.accepted_milli


@dataclass(frozen=True)
class Settlement:
    receipt: UUID
    game_us: int
    delivery: Delivery
    seller_credits_milli: int
    buyer_refund_milli: int

    def __post_init__(self) -> None:
        if (not isinstance(self.receipt, UUID) or type(self.game_us) is not int or self.game_us < 0
                or not isinstance(self.delivery, Delivery)
                or not integer(self.seller_credits_milli, 0, MAX_PAYMENT)
                or not integer(self.buyer_refund_milli, 0, MAX_PAYMENT)):
            raise ValueError('Invalid trade settlement')


@dataclass(frozen=True)
class Escrow:
    quantity_milli: int
    payment_milli: int
    created_us: int
    settlement: Settlement | None = None
    seller_claimed_milli: int = 0
    buyer_claimed_milli: int = 0

    def __post_init__(self) -> None:
        if (not integer(self.quantity_milli, 1, MAX_QUANTITY)
                or not integer(self.payment_milli, 1, MAX_PAYMENT)
                or type(self.created_us) is not int or self.created_us < 0):
            raise ValueError('Invalid trade escrow')
        record = self.settlement
        if record is not None:
            if (not isinstance(record, Settlement) or record.game_us < self.created_us
                    or record.delivery.quantity_milli != self.quantity_milli
                    or record.seller_credits_milli + record.buyer_refund_milli != self.payment_milli
                    or record.seller_credits_milli != self.payment_milli * record.delivery.accepted_milli // self.quantity_milli):
                raise ValueError('Unconserved trade settlement')
        if (not integer(self.seller_claimed_milli, 0, record.seller_credits_milli if record else 0)
                or not integer(self.buyer_claimed_milli, 0, record.buyer_refund_milli if record else 0)):
            raise ValueError('Invalid escrow claim')

    @property
    def held_milli(self) -> int:
        return self.payment_milli - self.seller_claimed_milli - self.buyer_claimed_milli


def finalize(escrow: Escrow, delivery: Delivery, receipt: UUID, game_us: int) -> tuple[Escrow, bool]:
    """A duplicate receipt changes nothing; conflicting replays cannot reallocate money.

    The world transaction must persist the returned state with actual cargo/city
    changes. The bool tells the caller whether this is a new settlement.
    """
    seller = escrow.payment_milli * delivery.accepted_milli // escrow.quantity_milli
    record = Settlement(receipt, game_us, delivery, seller, escrow.payment_milli - seller)
    if escrow.settlement is not None:
        if escrow.settlement != record:
            raise ValueError('Trade already settled with a different receipt or outcome')
        return escrow, False
    return replace(escrow, settlement=record), True


def claim(escrow: Escrow, beneficiary: Literal['seller', 'buyer'], room_milli: int) -> tuple[Escrow, int]:
    """Transfer only what fits; the remainder stays owned and held, without overflow."""
    if beneficiary not in {'seller', 'buyer'} or not integer(room_milli, 0, MAX_PAYMENT):
        raise ValueError('Invalid escrow beneficiary or storage room')
    record = escrow.settlement
    if record is None:
        raise ValueError('Trade payment remains reserved until settlement')
    if beneficiary == 'seller':
        amount = min(room_milli, record.seller_credits_milli - escrow.seller_claimed_milli)
        return replace(escrow, seller_claimed_milli=escrow.seller_claimed_milli + amount), amount
    amount = min(room_milli, record.buyer_refund_milli - escrow.buyer_claimed_milli)
    return replace(escrow, buyer_claimed_milli=escrow.buyer_claimed_milli + amount), amount
