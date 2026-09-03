"""Tests for app.dates."""

from __future__ import annotations

import unittest
from datetime import date

from app.dates import parse_iso_date, parse_month, previous_period_dates


class TestDates(unittest.TestCase):
    def test_parse_month(self) -> None:
        start, end = parse_month("2026-05")
        self.assertEqual(start, date(2026, 5, 1))
        self.assertEqual(end, date(2026, 5, 31))

    def test_parse_month_february(self) -> None:
        start, end = parse_month("2024-02")
        self.assertEqual(start, date(2024, 2, 1))
        self.assertEqual(end, date(2024, 2, 29))

    def test_previous_period(self) -> None:
        prev_start, prev_end = previous_period_dates(date(2026, 5, 1), date(2026, 5, 31))
        self.assertEqual(prev_end, date(2026, 4, 30))
        self.assertEqual(prev_start, date(2026, 3, 31))

    def test_parse_iso_date(self) -> None:
        self.assertEqual(parse_iso_date("2026-05-21"), date(2026, 5, 21))


if __name__ == "__main__":
    unittest.main()
