from datetime import datetime


def compute_freshness_lag_hours(
    posted_at: datetime | None, discovered_at: datetime
) -> float | None:
    """freshness_lag_hours = discovered_at - posted_at, in hours (specs/search.md
    'Freshness'). None when posted_at is unknown — excluded from the SLA
    denominator. The Evals unit (out of scope here) derives discovery_age_hours
    later directly from stored discovered_at, so nothing else needs computing."""
    if posted_at is None:
        return None
    return (discovered_at - posted_at).total_seconds() / 3600
