# Profile Service Spec

Phase 2 of `plan.md`. Refines `specs/spec.md` §4 (unit: Profile service) and §6 (domain model) for implementation. Must not contradict `spec.md`; if a conflict is found, `spec.md` wins and this file gets corrected.

Covers the full unit-1 responsibility per `spec.md` §4: **user/profile CRUD, resume ingest, chunk + embed** — DB layer through the ingest pipeline and read endpoints. Excludes anything that belongs to a later unit (search, tailoring, apply, interview) even where this unit lays groundwork for it (see Scope).

## Problem

Every later unit (search, tailoring, apply, interview) reads or writes profile/resume/event data, and the Tailoring agent (unit 3) specifically depends on retrievable, embedded resume chunks. Nothing downstream can be built until: the schema exists and is migration-controlled; a single-user profile can be created and edited; a resume can be ingested into a diffable, LLM-friendly `ResumeDocument`; and that document is chunked + embedded in a way a similarity query can retrieve later without a storage redesign.

## Scope / Non-scope

**In scope:**
- Postgres connection/session setup (SQLAlchemy 2.x, async engine), pgvector extension enabled via migration
- Alembic wired up; migration creates `users`, `profiles`, `resume_chunks`, `resume_versions`, `events` matching `spec.md` §6.2
- Embedding dimension chosen and pinned (unblocks `resume_chunks.embedding vector(N)`)
- Indexes from `spec.md` §6.2: HNSW on `resume_chunks.embedding`; unique `(profile_id, content_hash)`; btree `(profile_id, section)`; `events` indexes
- Single seeded user on first boot if none exists (`spec.md` §5)
- API key auth middleware (`Authorization: Bearer <APP_API_KEY>`) on all `/api/v1/*` except `GET /health`
- `GET/PUT /profiles/me` (`spec.md` §8.2)
- `POST /profiles/me/resume`: parse `pdf|docx|md|txt` or raw text → `ResumeDocument` → baseline `resume_versions` row (`job_id=null`, `status=active`, `generation_meta.source=ingest`)
- Chunking: split `ResumeDocument` into section/bullet-level `resume_chunks`, embed each, upsert by `content_hash` (dedup on re-ingest, delete-and-rewrite in one transaction)
- `GET /profiles/me/chunks` (metadata only, no vectors)
- A similarity-search helper function (used later by Tailoring, unit 3) — retrieval **mechanics** only, not retrieval **policy**
- Emit `profile.updated`, `resume.ingested` events
- DB + contract tests (transactional fixtures against real Postgres+pgvector)

**Out of scope (belongs to a later unit):**
- `jobs`, `applications`, `interview_sessions`, `interview_turns` tables
- Anything under `/jobs`, `/search`, `/resume-versions/{id}/diff|approve|reject` beyond what ingest needs to create the baseline version, `/applications`, `/interview/*`
- Retrieval **policy** (top-k selection, JD-aware querying, prompt assembly) — unit 1 exposes the similarity helper, unit 3 decides how to call it
- `mode=naive` / `mode=retrieval` tailoring generation — not this unit's concern at all

## Data model changes (delta vs specs/spec.md)

None intended for the five in-scope tables — this implements `spec.md` §6.2 as written. One deviation is required and flagged rather than silently applied:

- `resume_versions.job_id` is specified as `FK jobs(id) nullable`, but `jobs` doesn't exist until Phase 3 (Search agent). This migration creates `resume_versions.job_id` as a nullable `uuid` column **without** a `REFERENCES jobs(id)` constraint. The FK constraint is added in a Phase 3 migration once `jobs` exists.

**Embedding dimension (resolved):** local Ollama `nomic-embed-text`, dim **768**. `resume_chunks.embedding` is `vector(768)`. Originally pinned to Voyage AI `voyage-3-lite`/512 (satisfying `spec.md` §3's "Claude-adjacent provider" option) — superseded via migration `0003_embedding_dim_768` because no `ANTHROPIC_API_KEY`/`VOYAGE_API_KEY` was ever available; the codebase now has no Anthropic/Voyage client at all. Any future switch back to a paid provider needs its own migration, per §5's documented migration path.

## API contract (request/response + errors)

All from `spec.md` §8.1–8.2, reproduced here as the normative contract for this unit (no deltas):

#### `GET /health`
`200` `{ "status": "ok", "db": "ok" }`. `503` `{ "status": "degraded", "db": "error" }` if DB unreachable.

#### `GET /profiles/me`
`200` → ProfileResponse (`id`, `user_id`, `email`, `full_name`, `headline`, `location`, `links`, `skills`, `preferences`, `updated_at`). `401` if missing/invalid bearer token.

#### `PUT /profiles/me`
Body: partial or full profile fields (`full_name`, `headline`, `location`, `links`, `skills`, `preferences`). `200` → ProfileResponse. Emits `profile.updated`.

#### `POST /profiles/me/resume`
`multipart/form-data`: `file` optional XOR `text`. `200`: `{ "baseline_resume_version_id", "chunk_count", "document" }`. `400` if neither/both `file`/`text` present; `422` if parse fails.

#### `GET /profiles/me/chunks`
Query: `section?`. `200`: `{ "items": [{ "id", "section", "content", "metadata", "updated_at" }] }` — **no embedding vectors** in the response.

**Errors:** RFC7807-ish JSON (`spec.md` §8) — `{ "detail", "code", "errors" }`; common codes `unauthorized`, `not_found`, `validation_error`, `conflict`, `precondition_failed`, `upstream_error`.

## Algorithms / invariants

- **Auth:** single static API key from env `APP_API_KEY`; missing/mismatched bearer token → `401 unauthorized`. No per-user key management (single-user v1).
- **Seed:** on boot, if `users` table is empty, insert one row with email from env `SEED_USER_EMAIL`, defaulting to `dev@localhost` if unset. Idempotent — safe to run on every boot.
- **Resume parsing:** `pdf|docx|md|txt` → `ResumeDocument` (`spec.md` §6.3 shape: `full_name`, `headline`, `summary`, `skills`, `experience[]`, `education[]`, `projects[]`). Parsers: `pypdf` for `.pdf`, `python-docx` for `.docx`, direct read for `.md`/`.txt`. Section detection: markdown `#`/`##` headings recognized directly; for pdf/docx/txt, a standalone line matching (case-insensitive) `experience|education|skills|projects|summary` (or common synonyms — `work experience`, `employment`) starts a new section; unmatched leading content → `summary`, unmatched trailing content → `other`.
- **Baseline versioning:** first successful ingest creates `resume_versions` with `job_id=null`, `status=active`, `generation_meta={"source": "ingest"}`. A second ingest **updates that same row in place** (v1 has no baseline history — one row is "the" baseline, always).
- **Chunking:** split `ResumeDocument` by section; within `experience`/`education`/`projects`, chunk at the bullet-group level (one entry's bullets together, not one chunk per bullet) unless a section is short enough to be one chunk. Each chunk tagged with `section` (enum: `experience|education|project|skills|summary|other`).
- **content_hash:** `sha256` of normalized chunk content (whitespace-trimmed, case-preserved — normalization rule documented in Implementation notes). Used as the dedup key: unique `(profile_id, content_hash)`.
- **Re-ingest:** delete chunks for the profile whose `content_hash` no longer appears in the new document, upsert the rest, insert new — all inside one transaction (per `spec.md` §7.1: "prefer delete-and-rewrite within a transaction").
- **Embedding:** each chunk embedded at write time via Voyage AI `voyage-3-lite` (512-dim); `resume_chunks.metadata` stores `{"embedding_model": "voyage-3-lite"}` so later re-embeds after a model change are detectable.
- **Similarity helper:** a function (e.g. `find_similar_chunks(profile_id, query_embedding, top_k) -> list[ResumeChunk]`) using pgvector's HNSW index — the only contract the Tailoring agent needs from this unit. No JD-awareness, no prompt construction here.
- **Baseline uniqueness:** enforced structurally, not via a DB constraint — update-in-place (above) means there is only ever one `resume_versions` row with `job_id=null` per profile, so "at most one active baseline" holds by construction. No partial unique index needed this phase.
- **events:** append-only; app role should not need `UPDATE`/`DELETE` grants on this table (nice-to-have, not a blocking acceptance item this phase).

## Acceptance criteria

- [x] `alembic upgrade head` on a clean local Postgres (pgvector available) creates `users`, `profiles`, `resume_chunks`, `resume_versions`, `events` matching `spec.md` §6.2 column-for-column
- [x] `alembic downgrade base` cleanly reverses the migration
- [x] pgvector extension enabled via migration; `resume_chunks.embedding` is `vector(512)` (Voyage `voyage-3-lite`)
- [x] Indexes present: HNSW on `embedding`; unique `(profile_id, content_hash)`; btree `(profile_id, section)`; `events` `(kind, created_at desc)` / `(entity_type, entity_id)` / `(created_at desc)`
- [x] SQLAlchemy models exist for all five tables, no drift between model and migration
- [x] Seed creates exactly one `users` row on boot if none exists; idempotent across repeated boots
- [x] API key auth: valid bearer token passes, missing/invalid → `401` on all `/api/v1/*` except `/health`
- [x] `GET/PUT /profiles/me` round-trip `links` and `preferences` JSON without field loss (nested objects, arrays)
- [x] `POST /profiles/me/resume` with a fixture file and with raw `text` both produce a baseline `resume_versions` row (`status=active`, `job_id=null`, `generation_meta.source=ingest`) and ≥1 `resume_chunks` row with a non-null embedding
- [x] `400` when both or neither of `file`/`text` are given; `422` on unparseable input
- [x] Re-ingesting the same resume content does not create duplicate `resume_chunks` rows (`content_hash` dedup verified by test)
- [x] `GET /profiles/me/chunks` returns chunk metadata, filterable by `section`, and never includes raw embedding vectors
- [x] Similarity-search helper exists and is covered by a test asserting correct ranking across two chunks with distinct embeddings
- [x] Pytest suite (transactional fixtures, real Postgres+pgvector) green for: migrations, profile CRUD, ingest (file + text), dedup, chunk listing, similarity helper — becomes the template for later phases' DB/contract tests
- [x] `CLAUDE.md` "How to run tests" section updated with real install/run/test/lint commands (currently TBD)
- [x] Mistakes & corrections section below updated if the plan-mode proposal turns out wrong during execution

## Test plan

- Runner: pytest, per `spec.md` §12
- DB/contract tests against a real local Postgres+pgvector instance via `docker-compose.yml` (`pgvector/pgvector:pg16` image; separate `db` and `db_test` services), transactional fixtures (rollback per test)
- Contract tests via FastAPI `TestClient`/httpx ASGI for every endpoint listed above
- Golden fixtures under `/tests/fixtures`: one sample resume per supported format (`pdf`, `docx`, `md`, `txt`) small enough to keep in-repo
- No live network required for parsing (deterministic/local). The Voyage embedding call is network-bound — mock it by default; add `@pytest.mark.live` for an optional real-API test, per `spec.md` §12
- Explicit test: two `resume_chunks` with distinct embeddings → similarity query returns expected order (satisfies `spec.md` §10.1's similarity-helper criterion ahead of unit 3 needing it)

## Implementation notes for Claude Code (files, subagents)

- Single-agent scope for the DB layer + seed + auth (cohesive, not parallelizable)
- Resume parsing (multi-format: pdf/docx/md/txt) is plausibly a scoped subagent task once the DB layer lands — isolated module, clear interface (`bytes | str -> ResumeDocument`), testable independently with fixture files
- Likely files: `app/db.py` (engine/session), `app/models.py` or `app/models/*.py`, `alembic/` (env.py, `versions/`), `app/seed.py`, `app/auth.py` (bearer middleware), `app/routers/profiles.py`, `app/services/resume_parser.py`, `app/services/chunking.py`, `app/services/embeddings.py` (Voyage client wrapper), `docker-compose.yml` (new — `db` + `db_test` Postgres+pgvector services)
- New deps to add to `pyproject.toml`: `sqlalchemy`, `alembic`, `asyncpg`, `pgvector`, `pypdf`, `python-docx`, `voyageai` — dependency changes need explicit confirmation per `CLAUDE.md` Tier 2, so surface this list at plan-review time rather than installing silently
- `VOYAGE_API_KEY` required env var for the embeddings client — never hardcoded, never logged
- Keep migration and ORM model definitions as the single source of truth for schema — no hand-written SQL drifting from the models
- Do not implement `jobs`/`applications`/`interview_*` tables here even though referenced by FK in `spec.md` §6.2 — only the `job_id` FK gap needs a decision now

## Open questions

All resolved 2026-07-28 for this spec revision:

1. **Embedding model / dimension** → Voyage AI `voyage-3-lite`, dim 512. See Data model changes + Algorithms.
2. **Resume parsing library/approach** → `pypdf` (pdf), `python-docx` (docx), direct read (md/txt); regex/heading-based section detection. See Algorithms.
3. **`resume_versions.job_id` FK** → nullable uuid, no constraint until Phase 3 adds `jobs`. See Data model changes.
4. **Seed user email** → env `SEED_USER_EMAIL`, default `dev@localhost`. See Algorithms.
5. **Baseline resume re-ingest semantics** → update-in-place. See Algorithms.
6. **Local Postgres+pgvector for dev/test** → new `docker-compose.yml`, `db` + `db_test` services on `pgvector/pgvector:pg16`. See Implementation notes.
7. **`resume_versions` partial-uniqueness invariants** → app-level, and moot for the baseline case given #5 (update-in-place makes it structurally true). See Algorithms.

None of these are load-bearing for `spec.md` itself (all are either implementation choices `spec.md` explicitly deferred to this file, or narrower interpretations of an already-stated rule) — no changes needed upstream.

## Mistakes & corrections

- **Assumed:** `sqlalchemy` alone was enough for the async engine. **Actual:** needs the `[asyncio]` extra to pull in `greenlet`, or `create_async_engine` fails at runtime with `ValueError: the greenlet library is required`. Fixed by depending on `sqlalchemy[asyncio]>=2.0`.
- **Assumed:** a pooled `AsyncEngine` (SQLAlchemy's default pool) would work fine for both the app and the test suite. **Actual:** asyncpg connections are bound to the event loop they were opened in; pytest-anyio gives each test function its own loop, so pooled connections from one test broke the next with `InterfaceError: cannot perform operation: another operation is in progress`. Fixed by using `NullPool` for the engine everywhere (negligible cost for a single-user app) — alembic's own generated `env.py` template already does this for the same reason, which would have been a hint to check first.
- **Anticipated in the plan but still worth logging because it actually bit:** `pg_insert(ResumeChunk).values({"metadata": ...})` — the ORM-aware insert construct resolves dict keys against ORM attribute names, where `"metadata"` resolves to the reserved `DeclarativeBase.metadata` descriptor instead of the mapped `chunk_metadata` column, raising `AttributeError: 'MetaData' object has no attribute '_bulk_update_tuples'`. The ORM *model* was already designed around this collision (`chunk_metadata` Python attribute), but the raw upsert `values()` dict wasn't. Fixed by building the upsert off `ResumeChunk.__table__` (Core `Table`, raw column names) instead of the ORM class.
- **Bug, not a plan error:** the experience-entry date-range regex (`[^–-]+` to capture the start date) excluded plain hyphens, so it stopped at the internal hyphen in `2021-03` instead of the intended `–` separator between start/end dates, producing `start="2021"` instead of `"2021-03"`. Fixed by requiring the separator to be whitespace-bounded (`\s+[–-]\s+`), which doesn't match a hyphen embedded in a date. Caught by the parser smoke test before it reached the full suite.
- Repo needed `[tool.setuptools] packages = ["app"]` added to `pyproject.toml` — `pip install -e .` failed with "Multiple top-level packages discovered in a flat-layout: ['app', 'specs']" since setuptools' automatic package discovery picked up the non-code `specs/` directory too. Not a spec-correctness issue, just build config the spec didn't need to anticipate.
