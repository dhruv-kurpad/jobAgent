# Job Search Agent Platform — Product Spec

**Status:** drafted (v1)  
**Source of truth** for product behavior. Per-feature deep specs (`/specs/<feature>.md`) may refine this file for a phase but must not contradict it without updating this document.

Related: `@plan.md` (learning phases), `@CLAUDE.md` (dev conventions).

---

## 0. Document map

| Section | Purpose |
| --- | --- |
| 1–3 | Problem, goals, stack |
| 4 | Unit boundaries & build order |
| 5 | Resolved product decisions |
| 6 | Domain model (tables, enums, JSON shapes, indexes) |
| 7 | System behavior & loops |
| 8 | Full API contract |
| 9 | Event catalog |
| 10 | Feature acceptance criteria |
| 11 | Policies (retry, context, human gates) |
| 12 | Test & eval conventions |
| 13 | Out of scope / deferred |
| 14 | Per-feature spec template |
| 15 | Glossary |

---

## 1. Problem

Job seekers manually hunt listings across boards, rewrite resumes per role, fill repetitive ATS forms, and practice interviews without structured feedback. The work is repetitive, time-sensitive (good roles go stale), and easy to do badly under volume.

This platform automates the loop:

**discover → tailor → apply (human-gated where risky) → coach interviews**

The candidate stays in control of anything that could misrepresent them or fail loudly against a fragile form.

### Primary user

A single technical job seeker (v1 is single-user). They run the API locally or on Railway, configure search preferences once, and use the system as an always-on search + assist loop.

### Success looks like

1. New matching jobs appear in the app within **12 hours** of becoming discoverable.
2. Tailored resumes are retrieval-based, reviewable as diffs, and only become `active` after explicit approval.
3. Applications either submit cleanly via a known ATS adapter or stop in `needs_review` — never silently hammer a broken form.
4. Mock interviews produce separate content and delivery scores and adapt the next question from that feedback.
5. Every important outcome is in the event log and measurable by the eval harness.

---

## 2. Goals / Non-goals

### Goals

- Single candidate profile (structured fields + embedded resume chunks) as the source for tailoring and applications.
- Job discovery with a **12-hour freshness SLA** (defined in §7.2).
- Retrieval-based resume tailoring with human approval before `active`.
- Apply automation that is adapter-first, fail-loud on ambiguity, with Computer Use as fallback.
- Adaptive mock interviews with **two scoring passes** (content ≠ delivery).
- Append-only event log for search, tailor, apply, and interview outcomes.
- Lightweight eval harness: freshness, tailoring quality/cost/latency delta, apply success by ATS type.

### Non-goals (v1)

- Multi-tenant SaaS, orgs, or team seats
- Guaranteed auto-apply on first encounter of an unknown ATS fingerprint
- Scraping that violates site ToS as a primary acquisition strategy
- Replacing a human coach for negotiation / offer strategy
- Mobile apps or polished marketing UI (API + minimal internal UI is enough)
- Perfect ATS coverage (explicit fallback + human review is the design)

---

## 3. Stack

| Layer | Choice | Notes |
| --- | --- | --- |
| API | FastAPI (Python 3.12+) | Async where I/O bound (search poll, apply, LLM) |
| DB | Postgres 16 + pgvector | Embeddings for resume chunks; HNSW index |
| Migrations | Alembic | Required from Phase 2 onward |
| ORM | SQLAlchemy 2.x | |
| LLM | Claude API | Tailoring, interview scoring, optional JD summarization |
| Embeddings | Voyage / OpenAI-compatible embedding API *or* Claude-adjacent provider | Pin one in `/specs/profile.md` at Phase 2; store model id in chunk metadata |
| Browser | Playwright | Apply adapters |
| Fallback | Anthropic Computer Use | Uncovered / ambiguous forms |
| Scheduler | APScheduler or Railway cron hitting `POST /search/run` | Document chosen approach in `/specs/search.md` |
| Deploy | Railway | API + Postgres; media volume or object store |
| Dev tool | Claude Code | Spec → plan → execute |

---

## 4. Independently specable units

Build after Phase 0–1 scaffolding. Each unit gets `/specs/<feature>.md` before code.

| Order | Unit | Spec file | Responsibility | Depends on |
| --- | --- | --- | --- | --- |
| 1 | Profile service | `profile.md` | User/profile CRUD, resume ingest, chunk + embed | DB |
| 2 | Search agent | `search.md` | Source adapters, poll loop, dedup, freshness metrics | Profile preferences |
| 3 | Tailoring agent | `tailoring.md` | Retrieve → generate → diff → approve | Profile chunks, Jobs |
| 4 | Apply agent | `apply.md` | ATS fingerprint, Playwright, fail-loud, Computer Use | Active resume version, Jobs |
| 5 | Interview agent | `interview.md` | Session state machine, dual scoring, adapt | Profile (± job) |
| 6 | Evals | `evals.md` | SLA / quality / success reports | Events + prior units |

**Context isolation rule:** when implementing with Claude Code subagents, each adapter or unit receives only its interface + relevant files — not the whole monorepo narrative.

---

## 5. Resolved product decisions

These were open; they are now fixed for v1. Change only by editing this section.

| Decision | Choice | Rationale |
| --- | --- | --- |
| Auth | Single-user **API key** via `Authorization: Bearer <API_KEY>` (env `APP_API_KEY`) | Enough for personal deploy; no OAuth complexity in early phases |
| Users | One seeded user on first boot if none exists | Matches single-user v1 |
| Job sources (initial) | (1) **Remotive** public API (2) **Greenhouse Job Board API** for configured board tokens | Public/documented; ToS-friendlier than brittle HTML scrapes |
| Resume canonical format | **Structured JSON sections** (`ResumeDocument`) stored on `resume_versions.content`; markdown derived for display/diff | Diffable, LLM-friendly, exportable |
| Baseline resume | First successful ingest creates a `resume_versions` row with `job_id=null`, `status=active`, `generation_meta.source=ingest` | Apply/tailor always have a baseline |
| Embedding dim | Fixed at choose-time in Phase 2; migration required to change | Avoid silent dim mismatch |
| Interview media | Local `MEDIA_ROOT` in dev; Railway volume or S3-compatible bucket in prod (`MEDIA_BACKEND=local\|s3`) | Simple path; URI stored on turns |
| Search trigger | Both: periodic scheduler **and** `POST /search/run` | Dev ergonomics + always-on |
| Tailoring production path | Retrieval only (`mode=retrieval`). Naive full-dump allowed only via `mode=naive` for eval/blog experiments | Prevents accidental production dumps |
| Apply default | Requires `resume_versions.status=active` for that `job_id` (or explicit approved id) | Human gate |
| Timezone | All timestamps **UTC** (`timestamptz`) | |

---

## 6. Domain model

### 6.1 Enums

```text
resume_version_status: draft | pending_approval | active | rejected
application_status:    queued | in_progress | submitted | needs_review | failed | cancelled
interview_session_state: ask | capture | transcribe | score | adapt | done
resume_chunk_section:  experience | education | project | skills | summary | other
ats_type:              greenhouse | workday | lever | ashby | custom | computer_use | unknown
search_adapter:        remotive | greenhouse_board
```

### 6.2 Tables

#### `users`

| Column | Type | Constraints |
| --- | --- | --- |
| id | uuid | PK, default gen_random_uuid() |
| email | text | UNIQUE NOT NULL |
| created_at | timestamptz | NOT NULL, default now() |

#### `profiles`

| Column | Type | Constraints |
| --- | --- | --- |
| id | uuid | PK |
| user_id | uuid | FK users(id) UNIQUE NOT NULL |
| full_name | text | NOT NULL |
| headline | text | NOT NULL default '' |
| location | text | nullable |
| links | jsonb | NOT NULL default `{}` |
| skills | text[] | NOT NULL default `{}` |
| preferences | jsonb | NOT NULL default `{}` — see §6.3 |
| created_at | timestamptz | NOT NULL |
| updated_at | timestamptz | NOT NULL |

#### `resume_chunks`

| Column | Type | Constraints |
| --- | --- | --- |
| id | uuid | PK |
| profile_id | uuid | FK profiles(id) ON DELETE CASCADE |
| section | text | NOT NULL (enum values above) |
| content | text | NOT NULL |
| embedding | vector(N) | NOT NULL — N fixed in Phase 2 |
| metadata | jsonb | NOT NULL default `{}` |
| content_hash | text | NOT NULL — sha256 of normalized content; dedup on re-ingest |
| updated_at | timestamptz | NOT NULL |

Indexes: HNSW on `embedding`; unique `(profile_id, content_hash)`; btree `(profile_id, section)`.

#### `resume_versions`

| Column | Type | Constraints |
| --- | --- | --- |
| id | uuid | PK |
| profile_id | uuid | FK profiles(id) |
| job_id | uuid | FK jobs(id) nullable — null = baseline / general |
| content | jsonb | NOT NULL — `ResumeDocument` (§6.3) |
| status | text | NOT NULL |
| generation_meta | jsonb | NOT NULL default `{}` |
| created_at | timestamptz | NOT NULL |
| updated_at | timestamptz | NOT NULL |

Rules:

- At most **one** `active` version per `(profile_id, job_id)` where `job_id IS NOT NULL`.
- At most **one** baseline `active` where `job_id IS NULL`.
- Transition to `active` only via approve endpoint (except ingest-created baseline).
- Approving a new version for a job sets prior active for that job to `rejected` (or `superseded` if we add it later — v1: set prior to `rejected` with payload note).

#### `jobs`

| Column | Type | Constraints |
| --- | --- | --- |
| id | uuid | PK |
| external_id | text | NOT NULL |
| source | text | NOT NULL (`search_adapter`) |
| title | text | NOT NULL |
| company | text | NOT NULL |
| location | text | nullable |
| is_remote | boolean | NOT NULL default false |
| url | text | NOT NULL |
| description | text | NOT NULL |
| posted_at | timestamptz | nullable |
| discovered_at | timestamptz | NOT NULL |
| fingerprint | text | UNIQUE NOT NULL |
| raw | jsonb | NOT NULL |
| match_score | real | nullable — optional preference match |
| created_at | timestamptz | NOT NULL |

Unique `(source, external_id)` in addition to `fingerprint`.

**Fingerprint algorithm (normative):**

```text
fingerprint = sha256(
  lower(trim(source)) || "|" ||
  lower(trim(company)) || "|" ||
  lower(trim(title)) || "|" ||
  lower(trim(url_without_tracking_params))
)
```

If URL is missing/unstable, adapters may substitute `external_id` for the URL component; document per adapter.

#### `events`

Append-only. No updates/deletes in application code.

| Column | Type | Constraints |
| --- | --- | --- |
| id | uuid | PK |
| kind | text | NOT NULL — §9 |
| entity_type | text | NOT NULL |
| entity_id | uuid | NOT NULL |
| payload | jsonb | NOT NULL default `{}` |
| created_at | timestamptz | NOT NULL |

Indexes: `(kind, created_at desc)`, `(entity_type, entity_id)`, `(created_at desc)`.

#### `applications`

| Column | Type | Constraints |
| --- | --- | --- |
| id | uuid | PK |
| job_id | uuid | FK jobs(id) |
| profile_id | uuid | FK profiles(id) |
| resume_version_id | uuid | FK resume_versions(id) |
| status | text | NOT NULL |
| ats_type | text | NOT NULL default `unknown` |
| error | text | nullable |
| attempt_count | int | NOT NULL default 0 |
| last_screenshot_uri | text | nullable |
| created_at | timestamptz | NOT NULL |
| updated_at | timestamptz | NOT NULL |

#### `interview_sessions`

| Column | Type | Constraints |
| --- | --- | --- |
| id | uuid | PK |
| profile_id | uuid | FK |
| job_id | uuid | FK nullable |
| state | text | NOT NULL |
| rubric | jsonb | NOT NULL |
| max_turns | int | NOT NULL default 5 |
| created_at | timestamptz | NOT NULL |
| updated_at | timestamptz | NOT NULL |

#### `interview_turns`

| Column | Type | Constraints |
| --- | --- | --- |
| id | uuid | PK |
| session_id | uuid | FK ON DELETE CASCADE |
| turn_index | int | NOT NULL |
| question | text | NOT NULL |
| transcript | text | nullable |
| media_uri | text | nullable |
| content_score | jsonb | nullable — produced alone in content pass |
| delivery_score | jsonb | nullable — produced alone in delivery pass |
| created_at | timestamptz | NOT NULL |

Unique `(session_id, turn_index)`.

### 6.3 JSON shapes

#### `profiles.links`

```json
{
  "linkedin": "https://...",
  "github": "https://...",
  "portfolio": "https://...",
  "other": []
}
```

#### `profiles.preferences`

```json
{
  "titles": ["software engineer", "backend engineer"],
  "locations": ["San Francisco", "Remote"],
  "remote": "required | preferred | ok | no",
  "salary_min": 0,
  "salary_currency": "USD",
  "exclude_companies": [],
  "keywords_include": [],
  "keywords_exclude": [],
  "seniority": ["mid", "senior"]
}
```

#### `ResumeDocument` (`resume_versions.content`)

```json
{
  "full_name": "string",
  "headline": "string",
  "summary": "string",
  "skills": ["string"],
  "experience": [
    {
      "company": "string",
      "title": "string",
      "start": "YYYY-MM",
      "end": "YYYY-MM|present",
      "bullets": ["string"]
    }
  ],
  "education": [
    {
      "school": "string",
      "degree": "string",
      "end": "YYYY-MM",
      "details": ["string"]
    }
  ],
  "projects": [
    {
      "name": "string",
      "url": "string|null",
      "bullets": ["string"]
    }
  ]
}
```

#### `generation_meta`

```json
{
  "mode": "retrieval | naive | ingest",
  "model": "claude-...",
  "embedding_model": "string|null",
  "retrieved_chunk_ids": ["uuid"],
  "latency_ms": 0,
  "input_tokens": 0,
  "output_tokens": 0,
  "estimated_cost_usd": 0.0,
  "prompt_version": "tailor.v1"
}
```

#### `content_score` / `delivery_score`

```json
{
  "overall": 0.0,
  "dimensions": { "relevance": 0.0, "specificity": 0.0 },
  "notes": "string",
  "model": "claude-...",
  "prompt_version": "interview.content.v1"
}
```

Delivery dimensions include at least: `pacing`, `filler_words`, `clarity`. Content dimensions include at least: `relevance`, `correctness`, `structure`. Scores are floats in `[0, 1]`.

#### `interview_sessions.rubric`

```json
{
  "role_focus": "string",
  "must_cover": ["system design", "behavioral"],
  "prompt_versions": {
    "content": "interview.content.v1",
    "delivery": "interview.delivery.v1",
    "adapt": "interview.adapt.v1"
  }
}
```

---

## 7. System behavior & loops

### 7.1 Profile & resume ingest

1. Client `PUT /profiles/me` with structured fields.
2. Client `POST /profiles/me/resume` with file (`pdf|docx|md|txt`) or raw text.
3. Server parses → `ResumeDocument` → upserts baseline `resume_versions` (`active`, `job_id=null`).
4. Server splits into chunks by section/bullet group → embed → upsert `resume_chunks` by `content_hash`.
5. Emit `profile.updated` / `resume.ingested`.

Re-ingest replaces chunks for that profile (delete missing hashes or soft-replace — prefer delete-and-rewrite within a transaction).

### 7.2 Search loop & freshness SLA

**Loop:**

1. Scheduler or `POST /search/run` starts a run (`search.run.started`).
2. For each enabled adapter: fetch recent postings → normalize → fingerprint.
3. If fingerprint exists: skip insert; optionally emit `job.seen_duplicate`.
4. If new: insert `jobs`, emit `job.discovered` with freshness fields.
5. Optionally compute `match_score` against preferences; emit `job.matched` if above threshold (default 0.5 — configurable).
6. Emit `search.run.completed` with counts.

**Freshness SLA (normative):**

Let `posted_at` be the source-reported post time when available.

- **Primary metric** `freshness_lag_hours = (discovered_at - posted_at)` in hours when `posted_at` is present.
- **SLA target:** ≥ 90% of newly discovered jobs with known `posted_at` have `freshness_lag_hours ≤ 12` over a rolling 7-day window.
- When `posted_at` is null: track `discovery_age_hours` only for ops; **exclude from SLA denominator** but report separately as data-quality gap.

Adapters should poll at an interval that makes the SLA achievable (suggested default: every 1–2 hours; not rarer than every 6 hours).

**Search retries:** transient HTTP/network errors retry with exponential backoff (e.g. 3 attempts, 2s/8s/30s). Persistent adapter failure fails that adapter for the run, logs `search.adapter.failed`, does not fail the whole platform.

### 7.3 Tailoring loop

1. `POST /jobs/{id}/tailor` with `{ "mode": "retrieval" }` (default).
2. Embed or otherwise query JD against `resume_chunks` (top-k, default k=8; include mandatory `summary`/`skills` chunks if present).
3. Generate `ResumeDocument` with Claude using **only** retrieved chunks + structured profile header (name, links) + JD.
4. Persist `resume_versions` with `status=pending_approval`.
5. Emit `resume.tailored`.
6. Client reviews `GET .../diff`, then approve/reject.

**Forbidden in `mode=retrieval`:** stuffing the full unchunked resume or full profile dump into the prompt.

**`mode=naive`:** allowed for eval only; must set `generation_meta.mode=naive` and emit `resume.tailored_naive` so evals can compare.

### 7.4 Apply loop

1. `POST /jobs/{id}/apply` — resolve resume version (active for job, else error).
2. Create `applications` row `queued`; worker picks up → `in_progress`.
3. Open job URL with Playwright; **fingerprint ATS** (URL patterns, DOM markers, known script hosts).
4. Route:
   - Known adapter (`greenhouse`, `workday`, …) → fill + submit per adapter.
   - Unknown but form-like → optional Computer Use path if `allow_computer_use=true`.
   - Ambiguous / CAPTCHA / unexpected field / validation loop → **`needs_review`**, screenshot, event, **stop**.
5. Success → `submitted` + `apply.submitted`.
6. Hard failure (crash, timeout after budget) → `failed` + `apply.failed`.

**Apply retry policy:**

| Situation | Action |
| --- | --- |
| Transient browser crash / net blip before form interaction | Retry up to 2 times |
| Adapter uncertainty, unexpected field, CAPTCHA, login wall | `needs_review` — **no retry** |
| Validation error after submit attempt | `needs_review` — **no retry** |
| Explicit user `POST .../retry` after fixing review | New attempt, `attempt_count++` |

### 7.5 Interview loop (state machine)

States: `ask → capture → transcribe → score → adapt → (ask | done)`.

1. Create session → state `ask` → generate first question → stay until client answers.
2. Client posts media or transcript → `capture` then `transcribe` (skip capture if transcript-only).
3. `score`: run **content pass**, then **delivery pass** (two API calls / two prompts). Never one conflated prompt.
4. `adapt`: choose next question from rubric + scores; if `turn_index+1 >= max_turns` → `done`, else → `ask`.

Persist every turn; sessions are resumable via `GET`.

---

## 8. API contract

**Base path:** `/api/v1`  
**Auth:** all `/api/v1/*` except `GET /health` require `Authorization: Bearer <APP_API_KEY>`.  
**Errors:** RFC7807-ish JSON:

```json
{
  "detail": "Human readable",
  "code": "machine_code",
  "errors": { "field": ["msg"] }
}
```

Common codes: `unauthorized`, `not_found`, `validation_error`, `conflict`, `precondition_failed`, `upstream_error`.

IDs are UUID strings. Timestamps are ISO-8601 UTC.

---

### 8.1 Health

#### `GET /health`

Response `200`:

```json
{ "status": "ok", "db": "ok" }
```

If DB down: `503` `{ "status": "degraded", "db": "error" }`.

---

### 8.2 Profile

#### `GET /profiles/me`

`200` → ProfileResponse:

```json
{
  "id": "uuid",
  "user_id": "uuid",
  "email": "string",
  "full_name": "string",
  "headline": "string",
  "location": "string|null",
  "links": {},
  "skills": ["string"],
  "preferences": {},
  "updated_at": "iso"
}
```

#### `PUT /profiles/me`

Body: partial or full profile fields (`full_name`, `headline`, `location`, `links`, `skills`, `preferences`).  
`200` → ProfileResponse. Emits `profile.updated`.

#### `POST /profiles/me/resume`

`multipart/form-data`: `file` optional XOR `text` field.  
`200`:

```json
{
  "baseline_resume_version_id": "uuid",
  "chunk_count": 0,
  "document": {}
}
```

`400` if neither/both file and text; `422` if parse fails.

#### `GET /profiles/me/chunks`

Query: `section?`.  
`200`: `{ "items": [ { "id", "section", "content", "metadata", "updated_at" } ] }` — **no embedding vectors**.

---

### 8.3 Jobs / search

#### `GET /jobs`

Query: `since?` (iso), `source?`, `q?`, `limit?` (default 50, max 200), `cursor?`.  
`200`: `{ "items": [Job], "next_cursor": "string|null" }`.

Job:

```json
{
  "id": "uuid",
  "source": "remotive",
  "external_id": "string",
  "title": "string",
  "company": "string",
  "location": "string|null",
  "is_remote": true,
  "url": "string",
  "description": "string",
  "posted_at": "iso|null",
  "discovered_at": "iso",
  "fingerprint": "string",
  "match_score": 0.0,
  "freshness_lag_hours": 3.2
}
```

`freshness_lag_hours` is null when `posted_at` is null.

#### `GET /jobs/{id}`

`200` Job + `raw` included. `404` if missing.

#### `POST /search/run`

Body optional: `{ "adapters": ["remotive", "greenhouse_board"] }`.  
`202`:

```json
{
  "run_id": "uuid",
  "status": "started"
}
```

Completion is observable via events `search.run.completed` for `run_id`.

---

### 8.4 Tailoring

#### `POST /jobs/{id}/tailor`

Body:

```json
{
  "mode": "retrieval",
  "top_k": 8
}
```

`201`:

```json
{
  "resume_version": {
    "id": "uuid",
    "job_id": "uuid",
    "status": "pending_approval",
    "content": {},
    "generation_meta": {},
    "created_at": "iso"
  }
}
```

`404` job; `412` if no chunks / no profile.

#### `GET /resume-versions/{id}`

`200` full version including `generation_meta`.

#### `GET /resume-versions/{id}/diff`

Query: `against=baseline|active` (default `baseline`).  
`200`:

```json
{
  "against_version_id": "uuid",
  "unified_diff": "string",
  "structured_diff": { "summary": {}, "experience": [] }
}
```

Diff is over markdown rendering of `ResumeDocument` plus a structured field-level diff.

#### `POST /resume-versions/{id}/approve`

`200` version with `status=active`. Emits `resume.approved`.  
`409` if not `pending_approval`.

#### `POST /resume-versions/{id}/reject`

Body optional `{ "reason": "string" }`.  
`200` `status=rejected`. Emits `resume.rejected`.

---

### 8.5 Apply

#### `POST /jobs/{id}/apply`

Body:

```json
{
  "resume_version_id": "uuid|null",
  "allow_computer_use": false
}
```

If `resume_version_id` omitted, use active version for that job; else that id must be `active` or `pending_approval` is **rejected** (`412`) — only `active` may apply.

`202`:

```json
{
  "application": {
    "id": "uuid",
    "job_id": "uuid",
    "status": "queued",
    "ats_type": "unknown",
    "attempt_count": 0
  }
}
```

#### `GET /applications/{id}`

`200` application detail including `error`, `last_screenshot_uri`, timestamps.

#### `POST /applications/{id}/retry`

Allowed only from `needs_review` or `failed`.  
`202` resets to `queued`, increments `attempt_count`. Emits `apply.retry_requested`.

---

### 8.6 Interview

#### `POST /interview/sessions`

Body:

```json
{
  "job_id": "uuid|null",
  "max_turns": 5,
  "rubric": {}
}
```

`201` session with `state=ask` and first turn question populated (turn_index 0).

#### `GET /interview/sessions/{id}`

`200` session + ordered `turns`.

#### `POST /interview/sessions/{id}/answer`

`multipart`: `audio` or `video` optional; `transcript` optional text. At least one of media or transcript required.  
Advances capture → transcribe → score → adapt.  
`200` updated session.  
`409` if state is not awaiting answer (`ask` after question issued / equivalent ready state).

---

### 8.7 Events & evals

#### `GET /events`

Query: `kind?`, `entity_type?`, `entity_id?`, `since?`, `limit?`.  
`200`: `{ "items": [Event] }`.

#### `GET /evals/freshness`

`200`: SLA report for rolling window (default 7d): hit rate, p50/p95 lag, excluded-null `posted_at` count.

#### `GET /evals/tailoring`

Compares paired naive vs retrieval runs when both exist for same job; else returns available aggregates from `generation_meta`.

#### `GET /evals/apply`

Success rate by `ats_type` (`submitted / (submitted + failed + needs_review)` and a separate `submitted / attempted` definition documented in response).

---

## 9. Event catalog

| kind | entity_type | When |
| --- | --- | --- |
| `profile.updated` | profile | Profile PUT |
| `resume.ingested` | resume_version | Resume upload |
| `search.run.started` | search_run | Search begins |
| `search.run.completed` | search_run | Search ends |
| `search.adapter.failed` | search_run | Adapter error |
| `job.discovered` | job | New job inserted |
| `job.seen_duplicate` | job | Fingerprint hit |
| `job.matched` | job | Above match threshold |
| `resume.tailored` | resume_version | Retrieval tailor |
| `resume.tailored_naive` | resume_version | Naive tailor |
| `resume.approved` | resume_version | Approve |
| `resume.rejected` | resume_version | Reject |
| `apply.queued` | application | Apply created |
| `apply.submitted` | application | Success |
| `apply.needs_review` | application | Ambiguity / CAPTCHA / etc. |
| `apply.failed` | application | Hard failure |
| `apply.retry_requested` | application | User retry |
| `interview.session_started` | interview_session | Create |
| `interview.turn_scored` | interview_turn | After dual scores |
| `interview.session_completed` | interview_session | State done |

Payloads must include enough fields for evals (e.g. `job.discovered` includes `posted_at`, `discovered_at`, `freshness_lag_hours`).

---

## 10. Feature acceptance criteria

### 10.1 Profile service

- [ ] Migrations create `users`, `profiles`, `resume_chunks` (pgvector), `resume_versions`, `events`
- [ ] Seeded single user + API key auth works
- [ ] `GET/PUT /profiles/me` round-trip preferences and links
- [ ] Resume ingest produces baseline active `ResumeDocument` + ≥1 chunk with embedding
- [ ] Re-ingest is idempotent on `content_hash` (no duplicate chunk rows)
- [ ] Similarity query helper exists (used later by tailor) and is covered by a test with two distinct chunks
- [ ] Pytest suite green for profile CRUD + ingest; becomes the template for later phases
- [ ] Phase mistakes log started under `/specs/mistakes.md` or profile spec section

### 10.2 Search agent

- [ ] Remotive adapter + Greenhouse board adapter behind a shared `JobSourceAdapter` protocol
- [ ] Polling via scheduler and `POST /search/run`
- [ ] Dedup by fingerprint: second fetch does not insert duplicate jobs
- [ ] `job.discovered` events include freshness fields
- [ ] Docs state poll interval chosen to support 12h SLA
- [ ] Adapter failures isolated (one adapter down ≠ both skipped silently without events)
- [ ] Unit tests with fixture payloads; no live network required in CI

### 10.3 Tailoring agent

- [ ] Default tailor path uses top-k chunk retrieval; `generation_meta.retrieved_chunk_ids` non-empty
- [ ] New versions are `pending_approval` until approve
- [ ] Diff endpoint returns unified + structured diff vs baseline
- [ ] Approve activates and demotes previous active for that job
- [ ] `mode=naive` available and tagged for eval; not the default
- [ ] Side-by-side note or script capturing quality/cost/latency naive vs retrieval for at least one fixture JD

### 10.4 Apply agent

- [ ] ATS fingerprint distinguishes greenhouse / workday / unknown at minimum
- [ ] Playwright adapter path for at least one real ATS shape (fixtures/recorded network OK in CI)
- [ ] Ambiguity → `needs_review` + screenshot + event; no automatic retry loop
- [ ] Computer Use path invocable when `allow_computer_use=true` and adapter is unknown (may be mocked in CI)
- [ ] Terminal states always emit the corresponding apply event

### 10.5 Interview agent

- [ ] State machine transitions enforced; illegal answer in wrong state → `409`
- [ ] Content and delivery scores produced by separate model calls / prompts
- [ ] Sessions resumable; turns durable
- [ ] At least one rubric iteration documented using a real or fixture transcript

### 10.6 Evals

- [ ] `/evals/freshness` reports SLA hit rate vs 90%/12h target
- [ ] `/evals/tailoring` surfaces naive vs retrieval deltas when data exists
- [ ] `/evals/apply` breaks down by `ats_type`
- [ ] Capstone retrospective references plan-mode catches from mistakes log

---

## 11. Cross-cutting policies

| Concern | Policy |
| --- | --- |
| Search retries | Aggressive backoff on transient errors (≤3) |
| Apply retries | Only transient pre-form failures auto-retry (≤2); ambiguity → human |
| Context | Production tailor = retrieval; naive only for eval |
| Human gates | Apply requires `active` resume version; tailor requires approve |
| Audit | All catalogued kinds written to `events` |
| Secrets | API keys and board tokens via env only; never committed |
| Spec discipline | No phase implementation without updated feature spec + plan review |
| Subagents | One concern per subagent; minimal file/context handoff |
| Idempotency | Search fingerprints and chunk content hashes prevent dupes |

---

## 12. Test & eval conventions

Established in Phase 2; mandatory thereafter.

- **Runner:** pytest
- **DB tests:** transactional fixtures against Postgres+pgvector (Testcontainers or docker-compose `db_test`)
- **No network in CI default:** adapters and LLM calls mocked; optional `@pytest.mark.live` for local
- **Contract tests:** FastAPI `TestClient` / httpx ASGI for each endpoint in this spec as it lands
- **Golden fixtures:** sample JD, sample resume, sample Greenhouse/Remotive payloads under `/tests/fixtures`
- **Eval scripts:** readable reports (JSON + markdown) under `/evals/out` (gitignored)

Definition of done for a feature: acceptance checkboxes in §10 for that feature + tests green + feature spec mistakes section updated if the plan was wrong.

---

## 13. Out of scope / deferred

- OAuth / magic-link auth
- Multi-profile households
- Email notifications
- Chrome extension
- Automatic salary negotiation agents
- LinkedIn easy-apply automation
- Non-English interview coaching (v1 English only)

---

## 14. Per-feature spec template

Create `/specs/<feature>.md` before coding a phase:

```markdown
# <Feature> Spec

## Problem
## Scope / Non-scope
## Data model changes (delta vs specs/spec.md)
## API contract (request/response + errors)
## Algorithms / invariants
## Acceptance criteria
- [ ]
## Test plan
## Implementation notes for Claude Code (files, subagents)
## Open questions
## Mistakes & corrections
```

---

## 15. Glossary

| Term | Meaning |
| --- | --- |
| Baseline resume | Active `resume_versions` with `job_id=null` from ingest |
| Fingerprint | Stable hash deduping job postings across polls |
| Freshness lag | `discovered_at - posted_at` when posted_at known |
| Retrieval tailor | Generation using top-k resume chunks only |
| Naive tailor | Full resume + full JD in context (eval only) |
| Fail-loud | Stop and escalate instead of silent retry |
| Active resume | Human-approved version eligible for apply |

---

## Changelog

| Date | Change |
| --- | --- |
| 2026-07-27 | Initial sketch |
| 2026-07-27 | Full draft: resolved decisions, normative schemas, API bodies, loops, events, SLA, tests |
