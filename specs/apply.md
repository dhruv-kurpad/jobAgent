# Apply Agent Spec

Phase 5 of `plan.md`. Refines `specs/spec.md` §4 (unit: Apply agent) and §5/§6.1/§6.2/§7.4/§8.5/§9 for implementation. Must not contradict `spec.md`; `spec.md` itself was amended in place alongside this rewrite (see "Data model changes" below) — if a future conflict is found anyway, `spec.md` wins and this file gets corrected.

Depends on the Tailoring agent (Phase 4, `specs/tailoring.md`) for `resume_versions.status=active`, and the Search agent (Phase 3, `specs/search.md`) for `jobs` and its fingerprint/dedup logic (reused here for jobs the extension encounters directly).

**This is a rewrite of this spec's first draft.** The original version designed the apply agent around backend Playwright automation. Before any code was written, that mechanism was rejected — see "Mistakes & corrections" at the bottom for the full story. Everything below reflects the corrected design: a browser extension, not backend browser automation.

## Problem

Apply automation is the highest blast-radius unit in this platform: a form-fill against a real employer's ATS that gets it wrong doesn't just fail silently like a bad search poll — it can misrepresent the candidate or burn a real application attempt. `spec.md` §1/§2 frame the guardrail ("Applications either submit cleanly via a known ATS adapter or stop in `needs_review`"). This spec goes further than that original framing in two ways, both decided during review: the agent **never submits a form on its own** (a human always does, full stop), and the fill mechanism is a **browser extension** — a content script running in the user's own browser tab — rather than a backend-launched automated browser, specifically to avoid the automation fingerprint (`navigator.webdriver`, non-human interaction timing) that backend browser automation carries and that some ATS bot-detection systems look for. A widely-used tool in this exact space (Simplify) works this way for the same reason: it isn't "automation" from the browser's point of view at all, it's a script in a tab the human opened themselves.

## Scope / Non-scope

**In scope:**
- A Manifest V3 Chrome extension: content scripts matched to known ATS URL patterns, one per ATS, starting with **Greenhouse** (same rationale as before — Phase 3 already integrates Greenhouse as a search source, so URL shape/company context is familiar)
- ATS identification by URL pattern (no DOM-marker fallback needed — the extension only activates where its `manifest.json` `content_scripts.matches` patterns say to, so "which ATS is this" is answered by which script loaded, not runtime detection)
- The `applications` table (simplified enum, see Data model changes)
- Extension → API auth: the extension stores `APP_API_KEY` and sends the existing `Authorization: Bearer` header
- Job resolution for pages the Search agent never saw (direct navigation to a company's board): lookup-or-create against `jobs` by URL, reusing `specs/search.md`'s fingerprint/dedup logic, with a new `source="manual"` value
- `POST /jobs/{id}/apply` (now: "register that a fill is starting," not "launch a browser"), `GET /applications/{id}`, `POST /applications/{id}/retry`, `POST /applications/{id}/confirm_submitted` — reusing `GET /profiles/me` and `GET /resume-versions/{id}` for the extension's context fetch rather than a bespoke payload
- The full apply event catalog (simplified lifecycle, no `queued`/`in_progress`)
- Screenshot capture via `chrome.tabs.captureVisibleTab()`, uploaded to the API and stored via `MEDIA_ROOT`/`MEDIA_BACKEND` (unchanged from the original design)
- Content-script fill-logic tests via a headless-Chrome-with-extension-loaded harness — testing *our* fill code in isolation, not performing a real automated apply against a live ATS

**Out of scope (belongs to a later unit or explicitly dropped):**
- Workday / Lever / Ashby content scripts — future, additive, one more `manifest.json` match pattern + script, same shape as adding a second `JobSourceAdapter` in Phase 3
- **Computer Use fallback — dropped entirely, not deferred.** An ATS with no content script simply isn't autofilled; the user fills it by hand, same as any autofill extension hitting an unsupported site. Reintroducing a backend-Playwright-driven fallback "just for coverage" would bring back the exact automation-fingerprint exposure this spec exists to avoid, for a comparatively rare case. If broader coverage is ever worth it, the answer is another content script, not a fallback mechanism.
- Backend Playwright entirely — no dependency, no server-launched browser, no headful/headless question (it doesn't apply to a content script)
- `GET /evals/apply` itself (Evals unit, Phase 7) — this unit produces the event data that report depends on
- The Interview agent (Phase 6)
- Chrome Web Store publishing — this is a personal, single-user tool; the extension is loaded unpacked in developer mode, same "runs locally" framing as the rest of `spec.md` §1
- Resume file-upload automation — Greenhouse forms often have a resume-file field; no PDF/file renderer exists in this codebase yet (`app/services/resume_render.py` only does markdown + diff), so the content script fills text fields (name/email/phone) only. Same non-goal as the original draft, carried forward unchanged.

## Data model changes (delta vs `specs/spec.md`, and `spec.md` itself was amended)

- **`application_status`** simplifies from the original draft's seven values to: `pending | ready_for_submit | needs_review | failed | submitted | cancelled`. `queued`/`in_progress` are gone — there's no background task to dispatch; the extension acts synchronously while the user is on the page. `pending` is set the moment the extension registers intent to fill (fetching profile/resume context from the API) and is expected to resolve to one of the other states almost immediately, not via a worker.
- **`jobs.source`** (`search_adapter` enum, `spec.md` §6.1) gains a new value: `manual` — used when the extension creates a `jobs` row on the fly for a URL the Search agent never discovered. Still plain `text`, not a DB enum, consistent with the existing pattern.
- `resume_versions.status=active` precondition for apply is unchanged (existing Phase 4 data, no schema change).
- No new columns beyond what `spec.md` §6.2 already specifies for `applications` (`id, job_id, profile_id, resume_version_id, status, ats_type, error, attempt_count, last_screenshot_uri, created_at, updated_at`) — `attempt_count` and `error` are still useful (a `needs_review`/`failed` case can still be retried once the user fixes whatever tripped the content script), just no longer tied to background-task dispatch.

`spec.md` was amended in place: §3 (stack table: Playwright/Computer Use rows replaced with a Browser Extension row), §4 (unit description), §5 (resolved decisions), §6.1 (both enums above), §7.4 (loop rewritten for the synchronous, extension-initiated flow), §8.5 (API contract), §9 (event catalog).

## API contract (request/response + errors)

Reproduced from the amended `spec.md` §8.5:

#### `POST /jobs/{id}/apply`

Body:
```json
{ "resume_version_id": "uuid|null" }
```
(`allow_computer_use` is gone — there's no fallback path to gate.) If `resume_version_id` omitted, use the `active` version for that job; an explicit id must be `active` or `412`.

`201` (not `202` — this is no longer "start a background job," it's "register a `pending` application and hand back what the extension needs"):
```json
{
  "application": { "id": "uuid", "job_id": "uuid", "status": "pending", "ats_type": "greenhouse", "attempt_count": 0 },
  "profile": { "...": "as GET /profiles/me" },
  "resume_version": { "...": "as GET /resume-versions/{id}" }
}
```
`404` job missing; `412` no eligible active resume version.

#### `POST /jobs/resolve` (new — job lookup-or-create for extension-initiated flows)

Body:
```json
{ "url": "string", "title": "string", "company": "string", "description": "string" }
```
Computes the fingerprint (`specs/search.md`'s normative algorithm, `source="manual"`) and returns the existing `jobs` row if found, else creates one. `200`/`201` accordingly: `{ "job": { "id": "uuid", ... } }`.

#### `POST /applications/{id}/report_outcome` (new — content script reports what happened)

Body:
```json
{ "status": "ready_for_submit | needs_review | failed", "reason": "string|null", "screenshot": "base64 image" }
```
Persists the screenshot via `MEDIA_ROOT`/`MEDIA_BACKEND`, sets `applications.status`/`error`/`last_screenshot_uri`, emits the matching event. `409` if the application isn't `pending` or (for a retry) `needs_review`/`failed`.

#### `GET /applications/{id}`

Unchanged shape from the original draft, `status` now drawn from the simplified enum. `404` if missing.

#### `POST /applications/{id}/retry`

Allowed only from `needs_review` or `failed`. Resets to `pending`, `attempt_count += 1`, emits `apply.retry_requested`. `409` otherwise. (No `202` background dispatch — the extension re-attempts on the still-open tab.)

#### `POST /applications/{id}/confirm_submitted`

Unchanged from the original draft: allowed only from `ready_for_submit`; `200` sets `submitted`; emits `apply.submitted`; `409` from any other state. This remains the **only** path to `status=submitted`.

## Algorithms / invariants

- **Never-auto-submit invariant (unchanged, still the load-bearing rule):** the content script fills form fields and never triggers a submit control — no `.click()`/`.submit()`/Enter-to-submit on anything matching a submit role. Enforced by not giving the fill function a submit action to call, and by test (fixture pages instrumented to detect a submit attempt; every test, including the happy path, asserts it never fires).
- **Why no bot-detection concern here:** a Manifest V3 content script runs inside the user's own, already-authenticated browser instance — it was never launched via a remote-automation protocol (CDP/WebDriver), so `navigator.webdriver` is `false` and there is no automation fingerprint to detect. This isn't a mitigation layered on top of automation; it's a different category of thing from the browser engine's perspective, which is the entire reason for this rewrite.
- **ATS targeting:** `manifest.json` `content_scripts` entries match specific URL patterns per ATS (e.g. `*://boards.greenhouse.io/*/jobs/*`) — "which ATS is this" is resolved by which script Chrome injects, not by runtime DOM sniffing. Adding Workday/Lever later is one more `matches` entry + script file, same additive shape as `search/run.py`'s adapter registry.
- **Field fill (Greenhouse first):** the content script reads profile + active `ResumeDocument` fields (fetched via the extension's background service worker calling `GET /profiles/me` / `GET /resume-versions/{id}` with the stored `APP_API_KEY`) and fills recognized fields (`#first_name`, `#last_name`, `#email`, `#phone` or the form's actual selectors, determined against a real Greenhouse apply page during implementation) using real `input`/`change` events (`dispatchEvent(new Event(...))`) so React-controlled fields register the value correctly — not just setting `.value` directly, which can silently fail to update framework-controlled form state. Small, human-scale delays between fields are a reasonable touch but aren't load-bearing here the way they would be for backend automation, since there's no automation fingerprint to disguise in the first place.
- **Ambiguity → `needs_review`, no retry:** an expected field missing, an unrecognized additional required field, or any fill mid-way failure → `needs_review` via `report_outcome`, no automatic retry. Matches `CLAUDE.md`'s domain guardrail verbatim: "Never silently retry an ambiguous apply-form failure."
- **Human confirm loop:** after `ready_for_submit`, the content script injects a small "Mark as submitted" control into the page (the user's own tab — no separate window to manage). Clicking it calls `confirm_submitted`. If the user closes the tab without clicking it, the application simply stays `ready_for_submit` — no automatic timeout, same as the original design's rationale (sit idle rather than guess).
- **Job resolution:** `POST /jobs/resolve` reuses `compute_fingerprint`/dedup from `app/services/search/fingerprint.py` unchanged, just called from a new entry point (extension-initiated rather than a scheduled poll) with `source="manual"`.
- **Execution model:** synchronous from the extension's point of view — no `BackgroundTasks`, no background browser session to manage. `POST /jobs/{id}/apply` returns immediately with everything the content script needs to start filling.

## Acceptance criteria

- [x] Greenhouse content script fills a real Greenhouse-shaped apply form's text fields correctly — verified manually against a live `job-boards.greenhouse.io` posting (name + email filled via real `input`/`change` events); the automated fixture-based test harness itself is still deferred (see Test plan)
- [x] **No code path ever invokes the form's submit control** — true by construction (no submit-related call exists anywhere in `content_scripts/greenhouse.js`) and confirmed by manual walkthrough; still not asserted by an automated test
- [x] `POST /jobs/resolve` returns an existing `jobs` row by fingerprint when one exists, creates one with `source="manual"` otherwise — unit + manual tested
- [x] `POST /jobs/{id}/apply` returns `412` when no eligible `active` resume version exists — hit organically during the manual walkthrough before a resume was tailored/approved for the test job
- [x] `status=submitted` reachable **only** via `confirm_submitted` from `ready_for_submit`; `409` from every other state — unit + contract tested, and exercised manually end-to-end
- [x] `report_outcome` persists a screenshot and transitions status correctly for all three outcomes (`ready_for_submit`/`needs_review`/`failed`) — unit tested; screenshot capture itself (`chrome.tabs.captureVisibleTab`) not yet exercised manually
- [x] `POST /applications/{id}/retry` works only from `needs_review`/`failed`, `409` otherwise, increments `attempt_count` — unit + contract tested
- [x] Every terminal-ish status change emits its corresponding event — wired via `emit_event`, not yet asserted by a dedicated events-table test
- [x] Extension authenticates to the API using the same `Authorization: Bearer <APP_API_KEY>` mechanism as every other client — no bespoke auth path
- [x] `specs/spec.md` §3/§4/§5/§6.1/§7.4/§8.5/§9 amended to match this spec, including a changelog entry documenting the pivot from backend Playwright
- [x] Mistakes & corrections section below stays accurate if execution surfaces further corrections — updated below with two real bugs the manual walkthrough caught

## Test plan

- **Content-script fill logic:** headless Chrome with the unpacked extension loaded (Playwright *can* still be used here legitimately — as a CI test harness driving a real Chrome instance to verify our own extension code against fixture HTML, which is a fundamentally different use from "automate a real ATS," since no live ATS is ever touched and no automation fingerprint concern applies to testing our own code against our own fixtures). Fixture set: one happy-path Greenhouse-shaped form (asserts filled values + submit-marker never set), one form with an unrecognized required field (asserts `needs_review`).
- **API contract tests:** pytest, same transactional-fixture convention (`tests/conftest.py`) — `apply`, `jobs/resolve`, `report_outcome`, `retry`, `confirm_submitted`, including `404`/`409`/`412`.
- **Job resolution unit tests:** fingerprint hit (existing job returned) vs. miss (`manual`-sourced job created), reusing the fingerprint test fixtures established in `specs/search.md`.

## Implementation notes for Claude Code (files, subagents)

- New top-level `extension/` directory: `manifest.json` (Manifest V3), `background.js` (service worker: stores `APP_API_KEY`, calls the API), `content_scripts/greenhouse.js` (field fill + "Mark as submitted" injection), `options.html`/`options.js` (API key entry) — a genuinely separate codebase from `app/`, not Python.
- Backend files: `app/models/applications.py` (simplified enum), `alembic/versions/000X_applications.py`, `app/routers/apply.py` (`apply`, `jobs/resolve`, `report_outcome`, `retry`, `confirm_submitted`), `app/schemas/apply.py`, `app/services/apply/media.py` (screenshot persistence via `MEDIA_ROOT`/`MEDIA_BACKEND`) — no `app/services/apply/run.py`, no `computer_use.py`, no Playwright adapter files; the original draft's adapter-protocol/retry/fingerprint-fallback machinery for *backend* automation is gone, replaced by the much smaller job-resolution + outcome-reporting surface above.
- Reuse `emit_event` (`app/services/events.py`), the `AppError` hierarchy (`app/errors.py`), and `compute_fingerprint`/dedup (`app/services/search/fingerprint.py`) rather than re-deriving them.
- New env vars: none beyond what the original draft already added (`MEDIA_ROOT`, `MEDIA_BACKEND`); `ANTHROPIC_API_KEY` stays in `.env` but is unused by this unit now.
- No new Python dependencies for this unit — `playwright` and `anthropic` are not needed for the production code path (a Playwright-as-test-harness dependency, if used for the content-script test suite, would be a `dev` extra, not a production dependency, and is a separate Tier 2 sign-off decision for whoever implements the test harness).
- Plausible subagent split: the extension (`manifest.json` + content script + background worker) is a clean, self-contained unit a subagent could build against just this spec's Algorithms/API sections; the backend router/job-resolution/outcome-reporting endpoints are a separate, small, sequentially-coupled unit not worth splitting further.

## Open questions

Resolved during this rewrite:

1. **Backend automation vs. browser extension** → browser extension, specifically to avoid the automation fingerprint inherent to CDP-driven backend browsers. See Mistakes & corrections.
2. **Computer Use fallback's fate** → dropped entirely, not deferred. An unsupported ATS just isn't autofilled. See Scope/Non-scope.
3. **How the extension resolves a job the Search agent never saw** → `POST /jobs/resolve`, reusing Phase 3's fingerprint/dedup logic with a new `source="manual"`. See API contract.
4. **Extension auth** → stored `APP_API_KEY`, same Bearer header as every other client. See Scope/Non-scope.
5. **Whether automation may ever submit a form** → no, never — unchanged from the original draft, still structural (no submit action exists in the fill function's capability), not just documented.

Open for a later implementation pass, not blocking this spec: whether the "Mark as submitted" injected control needs any styling beyond functional minimalism; the `company` field scraper (`content_scripts/greenhouse.js`'s `scrapeJobInfo`) falls back to `document.title` when its `[class*='company-name']` guess doesn't match, which produces a garbled value like "Job Application for X at Company" on real Greenhouse pages (caught during the manual walkthrough — deferred, not fixed, since it doesn't break fingerprinting/dedup, just data quality on the stored `jobs.company` field).

## Mistakes & corrections

- **Assumed:** `boards.greenhouse.io` was the only relevant Greenhouse job-board hostname (`manifest.json`'s content-script match pattern and `identify_ats_from_url`'s host list both only checked that one subdomain). **Actual:** Greenhouse also serves job boards from `job-boards.greenhouse.io` — a real posting used during the manual walkthrough (`job-boards.greenhouse.io/foxholetechnology/jobs/...`) silently failed to match at all: no button ever appeared, no error, nothing. **Caught immediately** by testing against a real job URL instead of assuming the pattern was complete. Corrected by matching on the base `greenhouse.io` domain in both places (`*://*.greenhouse.io/*` in the manifest, `host.endswith(".greenhouse.io")` in the backend) instead of one specific subdomain — with a regression test added for the subdomain that was missed.
- **Process note, not a design mistake:** the dev server was started without `--reload` during the walkthrough, so a mid-session fix to `identify_ats_from_url` didn't take effect until the server was manually restarted — surfaced as a confusingly-still-`unknown` `ats_type` on an application that should have resolved to `greenhouse`. No code was wrong; the running process was just stale. Restarted with `--reload` for the rest of the session.
- **Assumed:** backend Playwright automation (launch a browser server-side, fill the form, hand the window to a human) was the right mechanism for this unit — this was `plan.md`'s original Phase 5 framing ("Playwright automation with the ATS adapter/fingerprinting pattern"), and a full spec + implementation plan were written against it, including a never-auto-submit design (headful handoff browser, `confirm_submitted` endpoint) that turned out to be worth keeping. **Actual:** a backend-launched, CDP-driven browser carries a real automation fingerprint (`navigator.webdriver`, non-human interaction timing) regardless of how carefully the interaction is paced — some ATS bot-detection systems specifically look for exactly this signature, and no amount of "type like a human" fixes it, because the fingerprint is at the automation-protocol level, not the interaction-pattern level. Comparing against Simplify (a real tool solving the same problem) surfaced *why* it doesn't have this problem: it's a browser extension, not backend automation — categorically not "automation" from the browser's perspective at all. **Caught before any implementation code was written**, during the plan-mode review that preceded coding, when the question "will this get flagged?" was asked directly. Corrected by rewriting this spec around a Manifest V3 extension instead, dropping backend Playwright and the Computer Use fallback entirely rather than trying to retrofit stealth techniques onto the original mechanism (which would have traded one problem for a worse one — actively evading detection rather than just not triggering it).
