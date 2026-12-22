"""Nightly reconciliation between our payments and the payment processor's settlement file.

Rules (from the finance team):
1. A payment is settled when the processor's file has a line with the same payment id AND the same amount.
   A line with the same id but a different amount is a mismatch: the payment is still unsettled.
2. The merchant fee is amount x rate / 100, in whole cents, rounded half up (0.5 cent goes up).
   Rates come from the merchant contract as text, for example "2.9".
"""


from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import TypedDict


class PaymentRecord(TypedDict):
    payment_id: str
    amount_cents: int


def find_unsettled(
    payments: Sequence[PaymentRecord],
    settlements: Sequence[PaymentRecord],
) -> list[str]:
    """Ids of the payments with no matching settlement, in the order of `payments`.

    payments and settlements are lists of dicts: {"payment_id": str, "amount_cents": int}.
    """
    settled_pairs = {(s["payment_id"], s["amount_cents"]) for s in settlements}
    return [
        p["payment_id"]
        for p in payments
        if (p["payment_id"], p["amount_cents"]) not in settled_pairs
    ]


def merchant_fee_cents(amount_cents: int, rate_percent: str) -> int:
    """Fee in whole cents for one payment. rate_percent is text, for example "2.9"."""
    rate = Decimal(rate_percent)
    if not rate.is_finite():
        raise ValueError(f"rate_percent must be finite, got {rate_percent!r}")
    amount = Decimal(amount_cents)
    prec = len(amount.as_tuple().digits) + len(rate.as_tuple().digits) + 2
    with localcontext(prec=max(prec, 28), rounding=ROUND_HALF_UP):
        fee = (amount * rate).scaleb(-2)
        return int(fee.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


if __name__ == "__main__":
    payments: list[PaymentRecord] = [
        {"payment_id": "p1", "amount_cents": 1000},
        {"payment_id": "p2", "amount_cents": 2500},
        {"payment_id": "p3", "amount_cents": 700},
    ]
    settlements: list[PaymentRecord] = [
        {"payment_id": "p1", "amount_cents": 1000},
        {"payment_id": "p2", "amount_cents": 2400},
    ]
    print("unsettled:", find_unsettled(payments, settlements))
    print("fee on 250 cents at 1%:", merchant_fee_cents(250, "1"))
