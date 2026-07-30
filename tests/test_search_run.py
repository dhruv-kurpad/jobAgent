from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.models import Event, Job
from app.services.search.adapters.base import RawPosting
from app.services.search.run import run_search

pytestmark = pytest.mark.anyio


class _StubAdapter:
    def __init__(
        self, source: str, postings: list[RawPosting] | None = None, fails: bool = False
    ) -> None:
        self.source = source
        self._postings = postings or []
        self._fails = fails

    async def fetch_recent(self) -> list[RawPosting]:
        if self._fails:
            raise RuntimeError("simulated adapter failure")
        return self._postings


def _posting(external_id: str) -> RawPosting:
    return RawPosting(
        external_id=external_id,
        source="remotive",
        title="Backend Engineer",
        company="Acme Corp",
        location="Remote",
        is_remote=True,
        url=f"https://example.com/jobs/{external_id}",
        description="We build things.",
        posted_at=datetime(2026, 7, 28, 12, 0, tzinfo=UTC),
        raw={"id": external_id},
    )


async def test_run_completes_with_one_adapter_failing(seeded, db_session):
    good = _StubAdapter("remotive", postings=[_posting("1")])
    bad = _StubAdapter("greenhouse_board", fails=True)

    result = await run_search(db_session, [good, bad], retry_attempts=1, retry_delays=())

    assert result.discovered == 1
    assert result.failed_adapters == ["greenhouse_board"]

    kinds = list((await db_session.execute(select(Event.kind))).scalars())
    assert "search.run.started" in kinds
    assert "search.run.completed" in kinds
    assert "search.adapter.failed" in kinds
    assert "job.discovered" in kinds


async def test_second_fetch_of_same_posting_dedups(seeded, db_session):
    adapter = _StubAdapter("remotive", postings=[_posting("2")])

    first = await run_search(db_session, [adapter], retry_attempts=1, retry_delays=())
    second = await run_search(db_session, [adapter], retry_attempts=1, retry_delays=())

    assert first.discovered == 1
    assert second.discovered == 0
    assert second.duplicates == 1

    jobs = list((await db_session.execute(select(Job).where(Job.external_id == "2"))).scalars())
    assert len(jobs) == 1

    kinds = list((await db_session.execute(select(Event.kind))).scalars())
    assert kinds.count("job.seen_duplicate") == 1


async def test_match_score_emits_job_matched_above_threshold(seeded, db_session):
    adapter = _StubAdapter("remotive", postings=[_posting("3")])

    result = await run_search(
        db_session, [adapter], match_threshold=0.1, retry_attempts=1, retry_delays=()
    )

    assert result.matched == 1
    kinds = list((await db_session.execute(select(Event.kind))).scalars())
    assert "job.matched" in kinds
