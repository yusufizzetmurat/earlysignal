"""Excess returns after events, against the index."""

from datetime import UTC, date, datetime, timedelta

import pytest

from app.services.prices import Series, event_day, excess_return


def _series(start: date, closes: list[float]) -> Series:
    days: list[date] = []
    d = start
    while len(days) < len(closes):
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return Series(days, closes)


def test_published_after_the_close_counts_from_the_next_day() -> None:
    assert event_day(datetime(2026, 9, 14, 16, 30, tzinfo=UTC)) == date(2026, 9, 15)  # 19:30 local
    assert event_day(datetime(2026, 9, 14, 7, 0, tzinfo=UTC)) == date(2026, 9, 14)


def test_excess_return_over_the_window() -> None:
    start = date(2026, 9, 7)  # Monday
    share = _series(start, [100, 100, 90, 81, 81, 81, 81, 81])
    index = _series(start, [100, 100, 100, 100, 100, 100, 100, 110])
    day = share.days[2]  # the share falls 10% on day 0 and again on day 1
    assert excess_return(share, index, day, (-1, 1)) == pytest.approx(-0.19)
    # [0, +5]: the share's -19% against the index's +10%
    assert excess_return(share, index, day, (0, 5)) == pytest.approx(-0.29)


def test_no_return_without_enough_prices() -> None:
    share = _series(date(2026, 9, 7), [100, 90])
    index = _series(date(2026, 9, 7), [100, 100])
    assert excess_return(share, index, share.days[1], (0, 5)) is None
