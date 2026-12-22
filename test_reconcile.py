"""Edge-case and performance tests for reconcile.py (standard library only)."""

import decimal
import random
import time
import unittest
from fractions import Fraction

import reconcile


def _pay(payment_id: str, amount_cents: int) -> reconcile.PaymentRecord:
    return {"payment_id": payment_id, "amount_cents": amount_cents}


def _exact_fee_half_away(amount_cents: int, rate_percent: str) -> int:
    """Independent exact rational oracle for amount * rate / 100, half away from zero."""
    rate = decimal.Decimal(rate_percent)
    num, den = (Fraction(amount_cents) * Fraction(rate) / 100).as_integer_ratio()
    sign = -1 if num < 0 else 1
    quotient, remainder = divmod(abs(num), den)
    if remainder * 2 >= den:
        quotient += 1
    return sign * quotient


class TestFindUnsettled(unittest.TestCase):
    def test_check_scenario_with_duplicates_and_mismatch(self) -> None:
        payments = [
            _pay("a", 1000),
            _pay("b", 2500),
            _pay("c", 700),
            _pay("d", 1200),
            _pay("e", 300),
            _pay("b", 2500),
        ]
        settlements = [
            _pay("d", 1200),
            _pay("b", 2400),
            _pay("a", 1000),
            _pay("x", 999),
            _pay("b", 2500),
            _pay("e", 30),
        ]
        self.assertEqual(reconcile.find_unsettled(payments, settlements), ["c", "e"])

    def test_empty_inputs(self) -> None:
        self.assertEqual(reconcile.find_unsettled([], []), [])
        self.assertEqual(reconcile.find_unsettled([], [_pay("a", 100)]), [])
        self.assertEqual(reconcile.find_unsettled([_pay("a", 100)], []), ["a"])

    def test_amount_and_id_matching_rules(self) -> None:
        cases = [
            ("exact match", [_pay("a", 100)], [_pay("a", 100)], []),
            ("overpaid by 1 cent", [_pay("a", 100)], [_pay("a", 101)], ["a"]),
            ("underpaid by 1 cent", [_pay("a", 100)], [_pay("a", 99)], ["a"]),
            ("different id same amount", [_pay("a", 100)], [_pay("b", 100)], ["a"]),
            ("zero match", [_pay("a", 0)], [_pay("a", 0)], []),
            ("zero vs positive", [_pay("a", 0)], [_pay("a", 1)], ["a"]),
            ("negative match", [_pay("a", -500)], [_pay("a", -500)], []),
            ("negative vs positive", [_pay("a", -500)], [_pay("a", 500)], ["a"]),
            ("huge int exact", [_pay("a", 10**18 + 1)], [_pay("a", 10**18)], ["a"]),
            ("case sensitive id", [_pay("A", 100)], [_pay("a", 100)], ["A"]),
            ("whitespace sensitive id", [_pay("a ", 100)], [_pay("a", 100)], ["a "]),
            ("unicode id", [_pay("pag-ç-1", 100)], [_pay("pag-ç-1", 100)], []),
        ]
        for label, payments, settlements, expected in cases:
            with self.subTest(label=label):
                self.assertEqual(reconcile.find_unsettled(payments, settlements), expected)

    def test_duplicates_and_order_preservation(self) -> None:
        cases = [
            (
                "duplicate unsettled preserves positions",
                [_pay("a", 100), _pay("b", 200), _pay("a", 100)],
                [],
                ["a", "b", "a"],
            ),
            (
                "duplicate id with different amounts settles only matching",
                [_pay("a", 100), _pay("a", 200)],
                [_pay("a", 100)],
                ["a"],
            ),
            (
                "mismatches before and after match still settle",
                [_pay("a", 100)],
                [_pay("a", 99), _pay("a", 100), _pay("a", 101)],
                [],
            ),
            (
                "preserves payment order regardless of settlement order",
                [_pay("z", 1), _pay("m", 2), _pay("a", 3)],
                [_pay("m", 2)],
                ["z", "a"],
            ),
        ]
        for label, payments, settlements, expected in cases:
            with self.subTest(label=label):
                self.assertEqual(reconcile.find_unsettled(payments, settlements), expected)

    def test_extra_keys_tuples_and_non_mutation(self) -> None:
        payments = [{"payment_id": "a", "amount_cents": 10, "currency": "USD"}, _pay("b", 20)]
        settlements = [{"payment_id": "a", "amount_cents": 10, "batch": 9}]
        payments_before = [dict(row) for row in payments]
        settlements_before = [dict(row) for row in settlements]

        result = reconcile.find_unsettled(tuple(payments), tuple(settlements))  # type: ignore[arg-type]

        self.assertEqual(result, ["b"])
        self.assertEqual(payments, payments_before)
        self.assertEqual(settlements, settlements_before)

    def test_scale_50k_performance(self) -> None:
        rng = random.Random(7)
        n = 50_000
        scenarios = ("random_missing", "all_wrong_amount", "all_same_id_diff_amount")
        for mode in scenarios:
            with self.subTest(mode=mode):
                if mode == "random_missing":
                    payments = [_pay(f"p{i:06d}", 100 + i % 9000) for i in range(n)]
                    settlements = [dict(row) for row in payments if row["payment_id"][-1] != "7"]
                    expected = [row["payment_id"] for row in payments if row["payment_id"][-1] == "7"]
                elif mode == "all_wrong_amount":
                    payments = [_pay(f"p{i:06d}", i) for i in range(n)]
                    settlements = [_pay(f"p{i:06d}", i + 1) for i in range(n)]
                    expected = [row["payment_id"] for row in payments]
                else:
                    payments = [_pay("same", i) for i in range(n)]
                    settlements = [_pay("same", i + n) for i in range(n)]
                    expected = ["same"] * n

                rng.shuffle(settlements)
                start = time.perf_counter()
                got = reconcile.find_unsettled(payments, settlements)  # type: ignore[arg-type]
                elapsed = time.perf_counter() - start

                self.assertEqual(got, expected)
                self.assertLess(elapsed, 5.0)


class TestMerchantFeeCents(unittest.TestCase):
    def test_half_up_ties_and_decimal_traps(self) -> None:
        cases = [
            # Half-cent ties (both even and odd integer parts must round up)
            (50, "1", 1),
            (150, "1", 2),
            (250, "1", 3),
            (350, "1", 4),
            (450, "1", 5),
            (1025, "2", 21),
            (4500, "0.5", 23),
            # Binary float precision traps
            (3000, "1.15", 35),
            (5500, "0.7", 39),
            (1005, "2.9", 29),
            (12345, "3.49", 431),
            (100, "2.675", 3),
            (1000, "2.675", 27),
            # Boundaries around 0.5 cent
            (1, "49.99", 0),
            (1, "50", 1),
            (1, "50.00", 1),
            (1, "50.01", 1),
            (10_000, "0.004999999", 0),
            (10_000, "0.005", 1),
            (10_000, "0.005000001", 1),
            # Zero and 100%
            (0, "0", 0),
            (0, "2.9", 0),
            (1000, "0", 0),
            (1000, "0.00", 0),
            (1000, "100", 1000),
        ]
        for amount_cents, rate_percent, expected in cases:
            with self.subTest(amount_cents=amount_cents, rate_percent=rate_percent):
                result = reconcile.merchant_fee_cents(amount_cents, rate_percent)
                self.assertIs(type(result), int)
                self.assertEqual(result, expected)

    def test_text_formats_and_signed_amounts(self) -> None:
        cases = [
            (250, " 1 ", 3),
            (250, "+1", 3),
            (250, "1.000", 3),
            (250, "01", 3),
            (250, "1e0", 3),
            (1000, "2.9e-1", 3),
            # Refunds round ties symmetrically away from zero (ROUND_HALF_UP)
            (-250, "1", -3),
            (-50, "1", -1),
            (-3000, "1.15", -35),
            (-100, "0.49", 0),
            (250, "-1", -3),
            (0, "-0.00", 0),
        ]
        for amount_cents, rate_percent, expected in cases:
            with self.subTest(amount_cents=amount_cents, rate_percent=rate_percent):
                self.assertEqual(reconcile.merchant_fee_cents(amount_cents, rate_percent), expected)

    def test_high_precision_and_no_double_rounding(self) -> None:
        cases = [
            (50, "0.9999999999999999999999999999", 0),
            (50, "1.0000000000000000000000000000", 1),
            (10**18 + 50, "1", 10**16 + 1),
            (10**29 + 50, "1", 10**27 + 1),
            (0, "1e+100", 0),
        ]
        for amount_cents, rate_percent, expected in cases:
            with self.subTest(amount_cents=amount_cents, rate_percent=rate_percent):
                self.assertEqual(reconcile.merchant_fee_cents(amount_cents, rate_percent), expected)

    def test_isolated_from_caller_decimal_context(self) -> None:
        with decimal.localcontext(prec=4, rounding=decimal.ROUND_DOWN):
            self.assertEqual(reconcile.merchant_fee_cents(250, "1"), 3)
            self.assertEqual(reconcile.merchant_fee_cents(3000, "1.15"), 35)
            self.assertEqual(reconcile.merchant_fee_cents(12345, "3.49"), 431)

    def test_matches_exact_fraction_oracle(self) -> None:
        rates = (
            "0",
            "0.01",
            "0.05",
            "0.1",
            "0.25",
            "0.29",
            "0.3",
            "0.5",
            "0.7",
            "0.99",
            "1",
            "1.15",
            "1.45",
            "1.5",
            "1.99",
            "2",
            "2.05",
            "2.5",
            "2.55",
            "2.675",
            "2.9",
            "2.99",
            "3.49",
            "4.4",
            "5",
            "7.5",
            "10",
            "12.345",
            "19.99",
            "100",
        )
        for rate in rates:
            for amount in range(0, 2001):
                self.assertEqual(
                    reconcile.merchant_fee_cents(amount, rate),
                    _exact_fee_half_away(amount, rate),
                    f"mismatch for amount={amount}, rate={rate!r}",
                )

    def test_invalid_rates_raise(self) -> None:
        for bad_rate in ("NaN", "Infinity", "-Infinity", "abc", ""):
            with (
                self.subTest(bad_rate=bad_rate),
                self.assertRaises((ValueError, decimal.InvalidOperation)),
            ):
                reconcile.merchant_fee_cents(100, bad_rate)


if __name__ == "__main__":
    unittest.main()
