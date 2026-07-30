# Search Agent Spec

Phase 3 of `plan.md`. Refines `specs/spec.md` §4 (unit: Search agent) and §6/§7.2/§8.3/§9 for implementation. Must not contradict `spec.md`; if a conflict is found, `spec.md` wins and this file gets corrected.

Depends on the Profile service (Phase 2, `specs/profile.md`) for `profiles.preferences`, used to compute `match_score`.

## Problem

Job postings go stale fast — a good role found late is as good as not found. `spec.md`'s top-level success criterion is that new matching jobs appear within **12 hours** of becoming discoverable (§1, §7.2). Nothing in this unit is optional relative to that number: the poll cadence, the dedup mechanism, and the freshness metric all exist to make that SLA measurable and hittable, not just "search working."

## Scope / Non-scope

**In scope:**
- `jobs` table migration (`spec.md` §6.2), plus completing the FK constraint on `resume_versions.job_id → jobs.id` that Phase 2 deliberately left off (see `specs/profile.md` "Data model changes")
- A shared `JobSourceAdapter` protocol (`spec.md` §4: "behind a shared protocol")
- Two adapters: Remotive (public API) and Greenhouse Job Board API (per configured board tokens) — per `spec.md` §5's resolved decision
- Fingerprint-based dedup on insert (normative algorithm in `spec.md` §6.2)
- Freshness metrics (`freshness_lag_hours`) computed and stored/exposed per job
- `match_score` computed against `profiles.preferences`, with `job.matched` emitted above threshold (default 0.5, configurable)
- Poll loop: both a scheduler and manual `POST /search/run` (per `spec.md` §5)
- `GET /jobs`, `GET /jobs/{id}`, `POST /search/run` (`spec.md` §8.3)
- Event emission: `search.run.started`, `search.run.completed`, `search.adapter.failed`, `job.discovered`, `job.seen_duplicate`, `job.matched`
- Adapter failure isolation (one adapter down doesn't take down the run)
- Unit tests against fixture payloads — no live network in CI (per `spec.md` §12)

**Out of scope (belongs to a later unit):**
- Anything under `/jobs/{id}/tailor`, `/jobs/{id}/apply` (Tailoring/Apply units)
- `GET /evals/freshness` itself (Evals unit, §10.6) — this unit is responsible for the data (`job.discovered` payload fields) that report depends on, not the report endpoint
- Any job source beyond Remotive + Greenhouse Board API (`spec.md` §2 non-goals: "Perfect ATS coverage" / additional sources are future work)

## Data model changes (delta vs specs/spec.md)

None to the `jobs` table itself — implements `spec.md` §6.2 as written, including the normative fingerprint algorithm.

One completion of a Phase 2 deferral: `resume_versions.job_id` was created in Phase 2 as a nullable `uuid` column **without** a foreign key, because `jobs` didn't exist yet (documented in `specs/profile.md`). This phase's migration adds:
```sql
ALTER TABLE resume_versions
  ADD CONSTRAINT resume_versions_job_id_fkey FOREIGN KEY (job_id) REFERENCES jobs(id);
```
`source` column stays plain `text` (not a DB enum), consistent with the Phase 2 pattern for `resume_chunks.section` / `resume_versions.status` — app-enforced via the `search_adapter` values (`remotive | greenhouse_board`), not a Postgres `ENUM` type.

## API contract (request/response + errors)

Reproduced from `spec.md` §8.3 as the normative contract for this unit (no deltas):

#### `GET /jobs`
Query: `since?` (iso), `source?`, `q?`, `limit?` (default 50, max 200), `cursor?`. `200`: `{ "items": [Job], "next_cursor": "string|null" }`. `freshness_lag_hours` is `null` when `posted_at` is null.

#### `GET /jobs/{id}`
`200` Job + `raw` included. `404` if missing.

#### `POST /search/run`
Body optional: `{ "adapters": ["remotive", "greenhouse_board"] }`. `202`: `{ "run_id": "uuid", "status": "started" }`. Completion observable via `search.run.completed` event for `run_id`.

## Algorithms / invariants

- **Fingerprint (normative, from `spec.md` §6.2):** `sha256(lower(trim(source)) || "|" || lower(trim(company)) || "|" || lower(trim(title)) || "|" || lower(trim(url_without_tracking_params)))`. If a source's URL is missing/unstable, adapters may substitute `external_id` for the URL component — documented per adapter.
- **Dedup:** unique constraint on `fingerprint` (and `(source, external_id)`) is the DB-level backstop; insert path checks first and emits `job.seen_duplicate` on a hit rather than relying solely on a caught constraint violation, so "duplicate" is a normal, logged outcome, not an error path.
- **`JobSourceAdapter` protocol:** `async def fetch_recent(self) -> list[RawPosting]` (adapter-specific fetch + normalize to a common shape) — `search.run` calls each enabled adapter, catches adapter-level exceptions individually (`search.adapter.failed` + continue), never lets one adapter's failure abort the run.
- **Freshness:** `freshness_lag_hours = (discovered_at - posted_at)` in hours when `posted_at` present; excluded from SLA denominator (but tracked separately as `discovery_age_hours`) when `posted_at` is null. Computed at discovery time and stored on the `job.discovered` event payload (per `spec.md` §9: "Payloads must include enough fields for evals").
- **Retries:** transient HTTP/network errors retry with exponential backoff, 3 attempts at 2s/8s/30s (`spec.md` §7.2, §11). Persistent failure after retries exhausted fails that adapter for the run only.
- **Match score (resolved):** weighted field overlap, score in `[0, 1]`, summed and clamped from independent checks against `profiles.preferences`: title keyword overlap (`preferences.titles` vs job title), seniority match (`preferences.seniority`), `keywords_include` present in the job text, `keywords_exclude` absent from the job text — each a fixed weight. Deliberately excludes `location`/`remote` matching from the score. `job.matched` emitted when `match_score >= threshold` (default 0.5, configurable).
- **Poll interval + scheduler (resolved):** in-process APScheduler running every **1 hour**, alongside `POST /search/run` for manual triggers — both drive the same underlying run function. 1-hour cadence leaves wide margin under the 12h SLA even if a run is occasionally missed.
- **Dedup mechanism (resolved):** check-then-insert — `SELECT` by `fingerprint` first; emit `job.seen_duplicate` on a hit, insert + `job.discovered` on a miss. The unique constraint on `fingerprint` remains the DB-level backstop for the small TOCTOU window, acceptable given single-process v1.
- **Dev scheduling (resolved):** `SEARCH_SCHEDULER_ENABLED` env flag, defaulting to `false` locally (so `uvicorn --reload` doesn't silently poll live Remotive/Greenhouse APIs in the background) and `true` in prod/Railway. `POST /search/run` is always available regardless of the flag, for manual testing.
- **Greenhouse board tokens (resolved):** `GREENHOUSE_BOARD_TOKENS` — comma-separated env var, read at startup, one Greenhouse adapter instance per token.

## Acceptance criteria

- [x] `jobs` table created via migration, matching `spec.md` §6.2 column-for-column; `resume_versions.job_id` FK constraint added
- [x] `JobSourceAdapter` protocol defined; Remotive adapter + Greenhouse Board adapter both implement it
- [x] `POST /search/run` and the scheduler both drive the same underlying run function (no duplicated logic)
- [x] Second fetch of the same posting does not insert a duplicate `jobs` row; emits `job.seen_duplicate` instead of `job.discovered`
- [x] `job.discovered` event payload includes `posted_at`, `discovered_at`, `freshness_lag_hours` (null-safe when `posted_at` missing)
- [x] `job.matched` emitted when `match_score` clears the configurable threshold (default 0.5)
- [x] One adapter raising an exception doesn't prevent the other adapter from running or the run from completing; `search.adapter.failed` emitted for the failing one
- [x] `search.run.started` / `search.run.completed` bracket every run (manual and scheduled), with counts in the completed payload
- [x] `GET /jobs` supports `since`/`source`/`q`/`limit`/`cursor` and returns `freshness_lag_hours` per item
- [x] `GET /jobs/{id}` returns `404` for a missing id, full `raw` payload otherwise
- [x] Unit tests run against recorded/fixture adapter payloads under `/tests/fixtures`; no live network required in CI
- [x] Docs (this file) state the chosen poll interval (1 hour, in-process APScheduler) and justify it against the 12h SLA
- [x] `SEARCH_SCHEDULER_ENABLED` defaults to `false` in dev, `true` in prod; `POST /search/run` works regardless
- [x] Mistakes & corrections section below updated if the plan-mode proposal turns out wrong during execution

## Test plan

- Runner: pytest, per `spec.md` §12, extending the transactional-fixture pattern established in Phase 2 (`tests/conftest.py`)
- Fixture payloads for both adapters under `/tests/fixtures` (one fixture with a fresh posting, one with a posting that should dedup on re-fetch, one malformed/edge-case payload per adapter)
- Adapter tests mock the HTTP layer entirely — assert normalization + fingerprinting, not network behavior
- `search.run` integration test: two adapters, one fixture-backed success + one forced failure, assert the run still completes and both event kinds land correctly
- Freshness calculation tested directly (`posted_at` present vs null cases) independent of the full run, since it's the number the whole unit exists to get right

## Implementation notes for Claude Code (files, subagents)

- This is the first unit where a per-adapter subagent split makes sense (`spec.md` §4's "Context isolation rule"): each adapter subagent gets only the `JobSourceAdapter` protocol definition + that adapter's API docs/fixtures, not the whole poll-loop/scheduler/dedup machinery
- Likely files: `app/models/jobs.py`, `alembic/versions/0002_jobs_and_resume_version_fk.py`, `app/services/search/adapters/{base,remotive,greenhouse}.py`, `app/services/search/run.py` (orchestration: fetch → normalize → fingerprint → dedup → match → events), `app/services/search/matching.py`, `app/routers/jobs.py`, `app/scheduler.py`
- Reuse `emit_event` (`app/services/events.py`) and the `AppError` hierarchy (`app/errors.py`) from Phase 2 rather than re-deriving them
- New env vars to add to `.env.example`: `GREENHOUSE_BOARD_TOKENS` (comma-separated), `SEARCH_SCHEDULER_ENABLED` (`true`/`false`)
- New dependency: `apscheduler` — needs explicit sign-off per `CLAUDE.md` Tier 2 before installing, same as Phase 2's dependency list

## Open questions

All resolved 2026-07-29 for this spec revision:

1. **Poll interval + scheduler mechanism** → in-process APScheduler, 1 hour. See Algorithms/invariants.
2. **Match-score algorithm** → weighted field overlap (title keywords, seniority, keywords_include/exclude; location/remote excluded). See Algorithms/invariants.
3. **Greenhouse board tokens** → `GREENHOUSE_BOARD_TOKENS` comma-separated env var. See Algorithms/invariants + Implementation notes.
4. **Dedup race handling** → check-then-insert (SELECT by fingerprint first). See Algorithms/invariants.
5. **Local dev scheduling** → `SEARCH_SCHEDULER_ENABLED` env flag, `false` in dev / `true` in prod. See Algorithms/invariants.

None of these are load-bearing for `spec.md` itself (all are implementation choices `spec.md` left to this file) — no changes needed upstream.

## Future extensibility — direct company career sites

A later phase will add direct company career-site sources from a user-provided company list, not through an aggregator. Two sub-cases with very different cost:

- **ATS-backed career pages** (company's "careers" page is actually a Greenhouse/Lever/Workday board under the hood) — cheap: extends the existing `JobSourceAdapter` pattern, likely just a per-company token/board-id list alongside `GREENHOUSE_BOARD_TOKENS`, or a new `Lever`/`Workday` adapter behind the same protocol. `source` staying plain `text` (not a DB enum) already means adding a new adapter identifier needs no migration.
- **Fully custom/self-hosted career pages** — expensive: no stable JSON API, needs HTML scraping or Playwright, closer in shape to the Apply agent's ATS-fingerprinting problem (`plan.md` Phase 5) than to this phase's simple polling adapters. Also brushes against the stated non-goal "scraping that violates site ToS as a primary acquisition strategy" (`spec.md` §2) — worth a ToS check per company before building.

To keep that phase additive rather than a rework, this phase keeps: the adapter registry in `run.py` as a simple list/dict (not hardcoded if/else) so a third+ adapter type doesn't touch existing ones; fingerprinting/retry/matching centralized and adapter-agnostic (see Algorithms/invariants); `source` as free text. When that phase starts, the input needed per company will be: name, career-site URL, and (if known) underlying ATS type — worth asking the user for that shape up front rather than guessing.

## Mistakes & corrections

- **Assumed:** `run_search`'s retry/backoff (3 attempts, 2s/8s/30s per spec) could stay hardcoded inside `with_retries`. **Actual:** a failure-isolation integration test (one adapter raising, asserting the run still completes) would have to sleep through the full backoff schedule to exercise it. Fixed by threading `retry_attempts`/`retry_delays` through `run_search(...)` as overridable parameters (defaulting to the spec'd values), so tests pass `retry_attempts=1, retry_delays=()` and run in milliseconds instead of ~40s.
- **Assumed (process, not design):** `.env` would have a `TEST_DATABASE_URL` entry matching `.env.example`, usable to point a manual `alembic upgrade head` at the `db_test` container for a pre-integration sanity check. **Actual:** only `DATABASE_URL` was present; `TEST_DATABASE_URL` was never added, and `tests/conftest.py` already has a hardcoded fallback (`postgresql+asyncpg://jobagents:jobagents@localhost:5433/jobagents_test`) that doesn't need it. Corrected by running the migration check through `pytest tests/test_migrations.py` (which uses that fixture) instead of manually exporting `DATABASE_URL` — no `.env` change needed, and the documented "How to run tests" flow in `CLAUDE.md` already covered this case.
- No corrections needed to the core design (fingerprint/retry/matching centralization, adapter registry shape, background-dispatch for `POST /search/run`) — both adapter subagents implemented the handed-over `JobSourceAdapter`/`RawPosting` interface exactly as specified, with no integration rework required.
