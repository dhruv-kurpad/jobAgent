from datetime import UTC, datetime, timedelta

from app.services.search.freshness import compute_freshness_lag_hours


def test_freshness_lag_computed_when_posted_at_present():
    posted_at = datetime(2026, 7, 29, 0, 0, tzinfo=UTC)
    discovered_at = posted_at + timedelta(hours=3, minutes=30)

    assert compute_freshness_lag_hours(posted_at, discovered_at) == 3.5


def test_freshness_lag_none_when_posted_at_missing():
    discovered_at = datetime(2026, 7, 29, 0, 0, tzinfo=UTC)

    assert compute_freshness_lag_hours(None, discovered_at) is None
