# Job Search Agent Platform

Multi-agent job search platform built with Claude Code as the primary development tool. Goal is agentic development practice (spec-driven work, multi-agent orchestration, context/loop engineering) — not ad-hoc "fix this bug" prompting.

Full learning plan: `@plan.md`. Specs live in `/specs` (source of truth). Each phase starts by writing/updating a spec, then plan mode → review → execute → verify against acceptance criteria.

## Stack & conventions

- **API:** FastAPI — routers per agent domain, Pydantic models for request/response, async endpoints
- **DB:** Postgres + pgvector — migrations via Alembic (once scaffolded), no raw SQL string interpolation
- **LLM:** Claude API — retrieval-first prompting (see "Don't" below), prompt/response logging for auditability
- **Browser automation:** Playwright — one adapter per ATS, shared retry/backoff utility
- **Deploy:** Azure
- **Dev tool:** Claude Code
- **Style:** type hints everywhere in Python, small functions over deep inheritance, no premature abstraction (see root Do/Don't)

## Architecture (agents)

Independently specable units — build in this order after foundation:

1. **Profile service** — structured profile + embedded resume chunks (pgvector)
2. **Search agent** — source adapters, polling loop, dedup via event log (12-hour freshness SLA)
3. **Tailoring agent** — retrieval-keyed resume generation, diff view, human approval before "active"
4. **Apply agent** — Playwright ATS adapters (Greenhouse/Workday/custom), retry vs fail-loud, Computer Use fallback
5. **Interview agent** — multimodal session state machine (ask → capture → transcribe → score → adapt)

## Plan mode vs execution mode

Strict separation, no blending:

**Plan mode:**
- Reasoning, investigation, and outlining an approach only
- Read-only actions are permitted only insofar as they inform the plan (reading files, `git status`/`diff`/`log`, grep/find) — no file edits, no `Write`/`Edit`, no shell commands that change state, no git actions, no test runs
- Ends with a concrete, reviewable plan — never partial execution "just to check something"
- Default mode for anything non-trivial (new feature, multi-file change, schema/API change, anything touching apply-automation or search-polling)

**Execution mode:**
- Entered only after a plan has been presented and explicitly approved
- Carries out exactly what was approved — edits, commands, tests, git — per the Permissions model below
- If execution reveals the plan was wrong or incomplete, stop, state that, and drop back to plan mode rather than improvising further changes

**Mode signaling:** state which mode is active at the top of each response. The switch between modes is explicit and human-triggered — never silent in either direction.

**Trivial exceptions (execution mode, no plan required):** single-file bug fixes with an obvious scoped root cause, test-only changes, doc/typo/formatting fixes, running read-only commands.

**Mistakes log:** when a plan turns out wrong, add a short entry to `/specs/<feature>.md` (or a `mistakes.md` alongside it) — what was assumed, what was actually true, one line each. Don't let this become a narrative; it's a lookup table for next time.

## Context hygiene

Strict, one-task-per-thread discipline:

**When to `/clear`:**
- Before starting a new phase/spec (e.g., moving from Search agent to Tailoring agent work)
- After a feature/bug/refactor is completed and approved — don't carry finished work forward into the next task
- Whenever a debugging tangent runs more than a couple of exchanges deep while the original task is still pending — clear and resume the original task fresh, citing what was learned in one line rather than dragging the whole exchange along
- Before switching from planning to execution if planning involved significant exploratory dead ends or rejected approaches not needed to perform the edits
- If a session drifts to touch a second spec/feature

**One task per thread:**
- One feature, one bug, or one refactor per conversation. A second, unrelated item that comes up mid-thread gets named explicitly, with a prompt to `/clear` and start a new thread — never silently folded in
- A task counts as "done" when its acceptance criteria (from the relevant `/specs/<feature>.md`) are met, not just when the immediate question is answered
- Subagents get only what their one task needs (a spec excerpt, relevant file paths) — never the whole repo or full conversation history

**Not mixing debugging, feature work, and planning:**
- Debugging a production issue is its own thread — don't run it inside a thread that's mid-plan for a new feature, and don't let a debugging session quietly turn into scope-creeping feature work
- Planning for feature/refactor work stays in plan mode in its own thread; a bug discovered while planning gets noted and deferred, not fixed in the same context, unless it blocks the plan itself
- If a bug fix turns out to need a design decision rather than a scoped fix, stop, flag it as feature/refactor-shaped, and treat it as a new spec-first task

**Task banner:** each response opens with `Task: <short description> | Mode: Plan/Execution`. If the task changes mid-thread, the banner updates and the change is flagged explicitly rather than drifting silently.

- Retrieval over dumping: never paste a full resume + full job description into a prompt when pgvector retrieval exists for that purpose; this applies to subagent prompts too
- Before starting a new phase, confirm the previous phase's acceptance criteria are met and its spec is up to date — don't let unfinished phases linger in context

## Subagents as scoped workers

A subagent is a fresh worker with its own context — no memory of the main conversation. It gets a self-contained task, only the context it needs (relevant file paths, a spec excerpt, explicit constraints — never the whole repo or chat history), and is expected to return a structured report.

**When to spawn one:**
- Isolated refactors confined to one module/file
- Focused test writing for a specific file/function once its behavior is spec'd
- Research/exploration (existing patterns, prior art in the codebase) that would otherwise burn main-context tokens on file contents not worth keeping around
- Independent, parallelizable work (e.g., two unrelated ATS adapters at once)

**When not to:** anything touching Tier 2/3 permissions (push, migrations, secrets), anything needing the plan/execution approval loop directly with the user, or scope small enough to just do inline.

**Lifecycle:**
1. **Define task** — self-contained prompt: goal, relevant file paths, constraints, expected report contents
2. **Run plan** — non-trivial subagent work reasons/investigates first; simple execution tasks go straight to work
3. **Execute** — subagent makes edits/runs commands within its scope, still bound by this repo's Tier 1 permissions
4. **Produce a report** — what changed, findings, deviations from the ask, open questions
5. **Hand back** — read the report, verify the actual diff/output directly (trust but verify — a report describes intent, not always ground truth) before treating the task as done against spec acceptance criteria

## Permissions model

Three tiers:

**1. Run without asking:**
- Read-only inspection: `ls`, `find`, `tree`, `pwd`, `cat`/reading files, `grep`/`rg`
- Read-only git: `git status`, `git diff`, `git log`, `git branch` (listing)
- Running the test suite: `pytest` (once wired up)
- Running the dev server locally: `uvicorn ...` (local, non-production)
- Lint/typecheck commands (once defined below)
- Non-destructive Docker: `docker ps`, `docker logs`, `docker build` (local, no push), `docker compose up` (local dev)
- Local file edits/creates within the current plan's scope (source, tests, `/specs`)

**2. Needs explicit confirmation each time:**
- `git push` (any branch), force-push, `git reset --hard`, amending already-pushed commits
- Schema migrations run against any non-local/shared database (`alembic upgrade/downgrade` outside a local dev DB)
- Installing, upgrading, or removing dependencies (`pip install`, `poetry add/remove`, etc.)
- Editing CI config files (e.g. `.github/workflows/*`)
- Any Docker command affecting shared/remote state: `docker push`, `docker rm -f`, `docker system prune`, `docker compose down -v`
- Deploying or touching Railway config
- Any Playwright run against a real ATS (not a sandbox/test fixture) — apply automation is high blast-radius by design
- Deleting files or branches, or any other destructive git operation not listed above
- Sending anything external (emails, Slack, PR comments) once those integrations exist

**3. Never run unless you type it yourself:**
- Editing, creating, or deleting anything under `.env`, credential files, or a secrets store; printing/echoing secret values
- Rotating, revoking, or regenerating API keys or tokens
- `rm -rf` on any path outside a scoped scratch/build directory (no broad recursive deletes)
- `DROP TABLE` / `DROP DATABASE` or equivalent destructive schema statements against any database
- `git push --force` to `main`/`master`
- `git clean -f` / `git reset --hard` combined with a force-push
- Disabling or bypassing CI checks, branch protection, or commit hooks (`--no-verify`, etc.)
- Publishing/releasing anything (package publish, container registry push intended for release, tagging a release)

## Guardrails and hooks

Behavioral pre-/post-tool checks, self-enforced on every relevant action (not `settings.json` hooks unless separately configured):

**Pre-tool:**
- *Before running tests:* confirm execution mode with an approved task in scope; state which test command will run and why; check `git status` first so stray uncommitted changes aren't silently swept into the run
- *Before editing files:* confirm the file is in scope of the current approved task/spec; refuse if it's in the Tier 3 "never" list (`.env`, credentials, secrets); check `git status` on that file so in-progress work isn't clobbered
- *Before committing:* confirm tests have been run and shown this session; review staged `git diff` for secrets/credentials/unrelated files before including them; confirm the commit message matches approved scope
- *Before pushing:* **never run `git push` unless (a) the test suite has just passed in this session, and (b) I explicitly restate the last test run result (command, pass/fail count) to you first.** No exceptions, no `--no-verify`. If tests haven't run this session or the last run failed, refuse and say so rather than pushing anyway or silently re-running tests

**Post-tool:**
- *After tests run:* summarize pass/fail counts and list failures with `file:line`; this becomes the "last test run result" the pre-push check relies on
- *After file edits:* show a brief diff summary (files changed, one line each); restate current task banner status
- *After commits:* show commit hash and message; restate repo state (branch, ahead/behind remote, clean/dirty)
- *After push (rare, gated):* restate what was pushed (branch, commit range) and confirm remote state matches

**Domain-specific guardrails (unchanged):**
- Never silently retry an ambiguous apply-form failure — escalate to human review per spec; only *search* polling may retry aggressively
- Log every apply/search outcome to the event log — this is a correctness requirement, not optional telemetry

## How to run tests

Established in Phase 2 (Profile service). Tests run against a real local Postgres+pgvector (no mocked DB layer) via `docker-compose.yml`'s `db_test` service, on a separate port/volume from the dev `db` service so test runs never touch dev data.

```bash
# Install (editable, with dev deps)
.venv/bin/pip install -e ".[dev]"

# Bring up dev Postgres+pgvector (first time / after a reboot)
docker compose up -d db

# Run the API locally (reads DATABASE_URL etc. from .env — see .env.example)
set -a && source .env && set +a
.venv/bin/uvicorn app.main:app --reload

# Run migrations against the dev DB
set -a && source .env && set +a
.venv/bin/alembic upgrade head

# Tests: bring up the test DB once, then just run pytest
docker compose up -d db_test
.venv/bin/pytest
```

`tests/conftest.py` sets `DATABASE_URL` to `TEST_DATABASE_URL` (or the `db_test` default) unconditionally before any app module is imported — pytest never touches whatever `DATABASE_URL` happens to be in your shell, so sourcing `.env` first is harmless. The suite runs Alembic migrations once per session (session-scoped autouse fixture) and wraps each test in a rollback-scoped SQLAlchemy savepoint for isolation. `POST /profiles/me/resume` calls a fake, deterministic embedding client in tests (see `FakeEmbeddingClient` in `conftest.py`) rather than the real (local Ollama) embedding backend; likewise `POST /jobs/{id}/tailor` calls a fake, deterministic LLM client (`FakeLLMClient`, overriding `get_llm_client` the same way) rather than the real (local Ollama) LLM backend.

Lint/typecheck: not wired up yet — propose in the plan for the phase that introduces them, then update this section immediately.

## Do

- Write/update a spec before any feature work
- Use plan mode for non-trivial changes; wait for review before executing
- Keep changes scoped to the current phase/spec
- Add tests with the profile service (Phase 2) and keep them green thereafter
- Prefer small, reviewable diffs
- Document where agent plans were wrong (mistakes log)
- `/clear` context between unrelated phases or debugging sessions

## Don't

- Skip Phase 0–1 / ship code without a spec just to move faster
- Dump full profile + full job description into LLM context when retrieval exists
- Silently retry apply-form automation on ambiguous failures
- Push without a passing test run (once tests exist — enforce via hooks)
- Expand scope beyond the current phase's acceptance criteria
- Conflate interview content-correctness and delivery scoring into one prompt
- Run destructive git operations or push without confirmation, even mid-flow
