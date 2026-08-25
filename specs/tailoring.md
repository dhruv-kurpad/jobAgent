# Tailoring Agent Spec

Phase 4 of `plan.md`. Refines `specs/spec.md` §4 (unit: Tailoring agent) and §5/§6.2/§6.3/§7.3/§8.4/§9 for implementation. Must not contradict `spec.md`; if a conflict is found, `spec.md` wins and this file gets corrected.

Depends on the Profile service (Phase 2, `specs/profile.md`) for `resume_chunks` and `find_similar_chunks`, and the Search agent (Phase 3, `specs/search.md`) for `jobs`.

## Problem

Retrieval-based tailoring is the actual subject of this unit, not resume generation per se. `spec.md` §5 already resolved the production decision — "Tailoring production path: Retrieval only (`mode=retrieval`). Naive full-dump allowed only via `mode=naive` for eval/blog experiments" — but a resolved decision isn't the same as a measured one. This unit's job is to make that contrast real: build both paths, and produce a concrete quality/cost/latency comparison for at least one fixture JD, not just assert that retrieval is better.

## Scope / Non-scope

**In scope:**
- `POST /jobs/{id}/tailor` for both `mode=retrieval` (default) and `mode=naive` (`spec.md` §7.3, §8.4)
- `GET /resume-versions/{id}`, `GET /resume-versions/{id}/diff`, `POST /resume-versions/{id}/approve`, `POST /resume-versions/{id}/reject` (`spec.md` §8.4)
- The Claude API client wrapper (no LLM client exists in the codebase yet)
- Retrieval-policy logic (JD-aware query embedding, top-k selection, mandatory `summary`/`skills` chunk inclusion) layered on top of the existing `find_similar_chunks` mechanics
- Markdown rendering of `ResumeDocument` plus unified + structured diff computation
- A one-off comparison script (not a persistent endpoint) satisfying `spec.md` §10.3's "side-by-side note or script capturing quality/cost/latency naive vs retrieval for at least one fixture JD"

**Out of scope (belongs to a later unit):**
- `GET /evals/tailoring` itself (Evals, §10.6 — Phase 7 capstone) — this unit is responsible for the `generation_meta` data that report depends on, not the report endpoint
- The Apply agent's consumption of `active` resume versions (Phase 5, `spec.md` §7.4/§8.5)
- Interview content/delivery scoring prompts (Phase 6) — a separate LLM-usage concern, not reused here beyond the client wrapper shape

## Data model changes (delta vs specs/spec.md)

None. `resume_chunks` and `resume_versions` already match `spec.md` §6.2 column-for-column as of Phase 3 (including the `resume_versions.job_id` FK added in `search.md`'s migration). This unit is pure service/router/prompt logic on existing tables — no new migration.

## API contract (request/response + errors)

Reproduced from `spec.md` §8.4 as the normative contract for this unit (no deltas):

#### `POST /jobs/{id}/tailor`
Body: `{ "mode": "retrieval", "top_k": 8 }` (`mode` defaults to `retrieval`; `top_k` defaults to 8).
`201`: `{ "resume_version": { "id", "job_id", "status": "pending_approval", "content": {}, "generation_meta": {}, "created_at" } }`.
`404` if job missing; `412` if no chunks or no profile exist for this user.

#### `GET /resume-versions/{id}`
`200` full version including `generation_meta`. `404` if missing.

#### `GET /resume-versions/{id}/diff`
Query: `against=baseline|active` (default `baseline`).
`200`: `{ "against_version_id", "unified_diff", "structured_diff": { "summary": {}, "experience": [] } }`.
Diff is computed over the markdown rendering of `ResumeDocument`, plus a structured field-level diff.

#### `POST /resume-versions/{id}/approve`
`200` version with `status=active`. Emits `resume.approved`.
`409` if not `pending_approval`.

#### `POST /resume-versions/{id}/reject`
Body optional: `{ "reason": "string" }`.
`200` `status=rejected`. Emits `resume.rejected`.

## Algorithms / invariants

- **Retrieval policy (resolved):** embed `jobs.description` with a single `embed()` call as the query vector. Fetch mandatory chunks first — all `resume_chunks` rows for the profile with `section IN ('summary', 'skills')`, not top-k'd — then fill remaining slots up to `top_k` via `find_similar_chunks` cosine ordering over the rest, excluding chunk ids already included as mandatory. If mandatory chunks alone exceed `top_k`, include all of them anyway (completeness over strict cap) and record the overage in `generation_meta` (e.g. `mandatory_chunk_count` vs `top_k` requested). This turns `spec.md` §7.3's "top-k... include mandatory summary/skills chunks if present" into a concrete, testable algorithm.
- **Generation prompt, retrieval mode:** structured profile header (name + links only, not the full profile row) + retrieved chunk contents + JD text, sent to Claude, requesting a `ResumeDocument`-shaped JSON response. Response is validated against the `ResumeDocument` Pydantic schema before persisting; on validation failure, regenerate once with the validation error appended to the prompt, then fail loud (no silent retry loop, consistent with `CLAUDE.md`'s "don't silently retry ambiguous failures" for this class of problem). Enforces `spec.md` §7.3's "Forbidden in `mode=retrieval`: stuffing the full unchunked resume or full profile dump into the prompt."
- **Generation prompt, naive mode:** full baseline `ResumeDocument` (markdown-rendered) + full JD text, zero retrieval calls, `generation_meta.retrieved_chunk_ids=[]`. Exists solely for the comparison exercise this phase requires; same output schema/validation path as retrieval mode. Emits `resume.tailored_naive` instead of `resume.tailored`, and sets `generation_meta.mode=naive` (`spec.md` §7.3, §9).
- **Diff computation:** a pure function `render_markdown(doc: ResumeDocument) -> str` renders a `ResumeDocument` to markdown. `unified_diff` is `difflib.unified_diff` over the rendered lines of the two versions being compared (stdlib, no new dependency). `structured_diff` is a hand-written field-level comparator producing:
  ```json
  {
    "summary": { "before": "string", "after": "string" },
    "skills": { "added": ["string"], "removed": ["string"] },
    "experience": [
      { "company": "string", "bullets_added": ["string"], "bullets_removed": ["string"] }
    ]
  }
  ```
  Deliberately simple (list-level add/remove per field, not word-level diffing) — this is a human review aid, not a merge tool.
- **Approve/reject invariants:** `approve` sets the target row `status=active` and, in the same transaction, sets any other `active` row sharing `(profile_id, job_id)` to `rejected` (`spec.md` §6.2 rule), then emits `resume.approved`; returns `409` if the target isn't currently `pending_approval`. `reject` sets `status=rejected` and emits `resume.rejected` with the optional `reason` in the event payload.
- **Cost/latency accounting:** a small `PRICING` constant (per-model $/M input and output tokens, keyed by model name) is used to compute `generation_meta.estimated_cost_usd`; `latency_ms` is measured around the single generation call. Both modes populate these fields identically so they're directly comparable. `PRICING` is currently empty — the only configured backend is local Ollama, which is free — so `estimated_cost_usd` is always `0.0` until a paid backend is added.
- **Model + prompt versioning (resolved):** default generation model is **`qwen3.5`** via local Ollama, overridable via `TAILORING_MODEL` env var. Originally `claude-sonnet-5` via Anthropic — superseded because no `ANTHROPIC_API_KEY` was ever available; the codebase now has no Anthropic client at all. `generation_meta.prompt_version="tailor.v1"` for both modes — retrieval and naive share a prompt version since they share the same output schema contract and differ only in context assembly, not in what's being asked of the model.
- **Synchronous execution (resolved):** unlike Search (scheduler-driven) or the future Apply agent (`202`/queued per `spec.md` §8.5), tailoring is synchronous: `POST /jobs/{id}/tailor` performs retrieval + generation inline and returns `201` with the fully-generated version. No background task, no job queue — a single LLM call per request is an acceptable latency trade-off at this phase's scale.

## Acceptance criteria

- [x] Default tailor path (`mode=retrieval`) uses top-k chunk retrieval with mandatory `summary`/`skills` inclusion; `generation_meta.retrieved_chunk_ids` is non-empty when chunks exist
- [x] New versions are created `pending_approval`, not `active`
- [x] `GET /resume-versions/{id}/diff` returns both `unified_diff` and `structured_diff`, defaulting comparison `against=baseline`
- [x] `POST /resume-versions/{id}/approve` activates the target and demotes any prior `active` version for that `(profile_id, job_id)` to `rejected`
- [x] `mode=naive` is available and tagged (`generation_meta.mode=naive`, `resume.tailored_naive` event) but is not the default
- [x] Forbidden-context invariant holds: `mode=retrieval` prompts never include the full unchunked resume or full profile dump
- [x] A comparison script or note captures quality/cost/latency for naive vs retrieval on at least one fixture JD (`spec.md` §10.3) — `evals/tailoring_compare.py` + `tests/fixtures/job_description.txt`. Runs against local Ollama (`qwen3.5` + `nomic-embed-text`), no API key required — see `specs/profile.md`'s embedding-dimension note for why Anthropic/Voyage aren't used.
- [x] Pytest suite green for all five endpoints plus the retrieval-policy and diff-comparator unit tests — 68/68 passing
- [x] Mistakes & corrections section below updated if the plan-mode proposal turns out wrong during execution — nothing wrong; no updates needed

## Test plan

- Runner: pytest, per `spec.md` §12, extending the transactional-fixture pattern from `tests/conftest.py`
- New `FakeLLMClient` in `tests/conftest.py`, deterministic, same shape/wiring convention as the existing `FakeEmbeddingClient` — dependency-overridden via `get_llm_client` in the `client` fixture
- Reuse the `seeded` fixture (profile + user) and `FakeEmbeddingClient` for chunk embeddings
- At least one fixture JD text file under `/tests/fixtures` for both the contract tests and the comparison script
- Contract tests per endpoint (httpx ASGI `client` fixture, per `spec.md` §12): tailor (both modes), get version, diff, approve, reject, including the `404`/`412`/`409` error cases
- Unit tests, independent of DB/LLM: the mandatory-chunk-inclusion retrieval policy function, and the structured/unified diff comparator against small hand-built `ResumeDocument` pairs

## Implementation notes for Claude Code (files, subagents)

- New dependency: `anthropic` — **Tier 2, needs explicit sign-off before installing**, same as Phase 3's `apscheduler`
- New env vars for `.env.example`: `ANTHROPIC_API_KEY`, `TAILORING_MODEL` (default `claude-sonnet-5`)
- Likely files: `app/services/llm.py` (Protocol + `AnthropicLLMClient` + `get_llm_client()`, mirroring `app/services/embeddings.py`'s shape), `app/services/tailoring.py` (retrieval policy + generation orchestration), `app/services/resume_render.py` (markdown rendering + unified/structured diff — pure functions, no DB/LLM dependency), `app/services/tailoring_prompts.py` (prompt templates + `PROMPT_VERSION` constant), `app/schemas/tailoring.py`, `app/routers/tailoring.py`, plus a one-off `evals/tailoring_compare.py` script per `spec.md` §12's "readable reports (JSON + markdown) under `/evals/out` (gitignored)" convention
- Reuse `emit_event` (`app/services/events.py`) and the `AppError` hierarchy (`app/errors.py`) from Phase 2 rather than re-deriving them
- One plausible subagent split for the execution task: `resume_render.py` (pure, no DB/LLM/HTTP dependency — easy to isolate and unit-test in a fresh context) versus everything touching `llm.py` / `tailoring.py` / the router, which is too sequentially coupled (retrieve → generate → persist) to split further

## Open questions

All resolved 2026-07-30 for this spec revision:

1. **Retrieval mandatory-chunk-inclusion algorithm** → mandatory `summary`/`skills` chunks fetched in full, remaining `top_k` slots filled by cosine-ordered `find_similar_chunks`, excluding duplicates; overage allowed if mandatory alone exceeds `top_k`. See Algorithms/invariants.
2. **Structured diff shape** → field-level add/remove per section (summary before/after, skills added/removed, per-company bullets added/removed), not word-level. See Algorithms/invariants.
3. **Default generation model** → `claude-sonnet-5`, env-overridable via `TAILORING_MODEL`. User-selected during plan review (quality over cost, since resume quality feeds the later Apply agent).
4. **Cost accounting mechanism** → a `PRICING` constant keyed by model name, computed from Anthropic response usage fields. See Algorithms/invariants.
5. **Synchronous vs background execution** → synchronous inline (matches `spec.md` §8.4's `201` with full content), unlike Search/Apply's async patterns. See Algorithms/invariants.

None of these are load-bearing for `spec.md` itself (all are implementation choices `spec.md` left to this file) — no changes needed upstream.

## Mistakes & corrections

Nothing executed yet — this section will be updated during/after implementation if any part of this plan turns out wrong.
