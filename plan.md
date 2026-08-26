Learning-to-Build Plan: Job Search Agent Platform with Claude Code

Goal: Dhruv builds the multi-agent job search platform using Claude Code as the primary dev tool, gaining real agentic-development experience (spec-driven dev, multi-agent orchestration, context/loop engineering) — not just "ask the model to fix a bug." Each phase closes with a blog post, so the series itself becomes a portfolio artifact documenting the competency.

Stack: FastAPI, Postgres + pgvector, Claude API, Playwright, Railway, Claude Code (dev tool)

Phase 0 — Environment & Tool Fluency

Objective: Learn Claude Code as a development environment, not a chatbot.

Build:

Set up the repo, CLAUDE.md (project memory: stack, conventions, how to run tests, do/don't list)
Learn the core primitives: plan mode vs. execution mode, /clear and context hygiene, permissions model (what Claude Code can run without asking), custom slash commands
Learn subagents: how to delegate a scoped task to a subagent with its own context window and report back to the main session
Learn hooks (pre/post tool-use) for guardrails — e.g., block git push without a passing test run
Small throwaway exercise: have Claude Code scaffold a trivial FastAPI health-check endpoint end-to-end (repo init → code → test → commit) to exercise the whole loop once, cheaply

Blog post 1: "Learning Claude Code as a dev environment" — the primitives, the CLAUDE.md philosophy, first impressions vs. chat-based prompting.

Phase 1 — Spec-Driven Development Fundamentals

Objective: Learn to write specs for an agent to execute against, not just prompts.

Build:

Write a lightweight PRD/spec template for this project (problem, data model, API contract, acceptance criteria per feature)
Practice the loop: spec → plan mode (Claude Code proposes an implementation plan against the spec) → review/edit the plan → execute → verify against acceptance criteria
Introduce task decomposition: break the platform into independently specable units (profile service, search agent, tailoring agent, apply agent, interview agent) before writing code for any of them
Set up a /specs directory in-repo as the source of truth; each phase below starts by writing/updating a spec file before touching code

Blog post 2: "Spec-driven dev with an agent" — how writing specs for Claude Code differs from writing tickets for a human, and from ad-hoc prompting.

Phase 2 — Foundation: Data Layer & Profile Service

Objective: First real feature build, single-agent scope, to prove out the spec→plan→build→verify loop on something simple before adding multi-agent complexity.

Build:

Postgres + pgvector schema for user profile (structured fields + embedded resume chunks)
FastAPI CRUD for profile
Have Dhruv write the spec, use plan mode to get Claude Code's implementation plan, critique/adjust it before approving execution
Establish test conventions here (this becomes the safety net for every later phase)

Blog post 3: "Building the foundation — and catching where the agent's plan was wrong before it wrote code."

Phase 3 — Multi-Agent Orchestration: Job Search Loop

Objective: First loop-engineering feature — introduces scheduling, dedup, and the always-on-agent pattern.

Build:

Source adapters (start with 1–2 job boards/ATS APIs), polling loop, dedup against an event log
This is the first place multiple Claude Code subagents make sense: one subagent per source adapter, coordinated by a main session — good place to practice context isolation (each subagent gets only what it needs, not the whole project context)
Discuss and implement the 12-hour freshness goal as an explicit design constraint, not an afterthought

Blog post 4: "Multi-agent orchestration — dividing work across subagents and why context isolation matters."

Phase 4 — Context Engineering: Resume Tailoring Agent

Objective: Practice deliberate context assembly (RAG) as a discipline, distinct from "give the model everything."

Build:

Retrieval from the pgvector profile store keyed to a target job description
Tailoring generation + diff view + human approval step before marking a resume version "active"
Exercise: have Dhruv deliberately build a bad version first (dump full profile + full JD into context, no retrieval) and compare quality/cost/latency against the retrieval-based version — a concrete before/after for the blog

Blog post 5: "Context engineering in practice — what changed when I stopped dumping everything into the prompt."

Phase 5 — Loop Engineering: Apply Automation

Objective: Hardest reliability problem in the system — good material on failure handling, not just happy-path agent loops.

Build:

Browser-extension (Manifest V3) content scripts, one per ATS (Greenhouse/Workday/custom detection via URL-pattern matching)
Explicit retry vs. fail-loud policy: search polling can retry aggressively, apply automation should escalate to human review on ambiguity rather than silently retrying against a fragile form
No backend automation fallback — an ATS with no content script is simply not autofilled
Log every outcome to the event log for auditability

Blog post 6: "Loop engineering for reliability — designing for failure, not just success." (now with a concrete mid-flight pivot to use as the failure-handling example — see mistakes log below)

**Mistakes log (caught in plan mode, before any code was written):** Assumed backend Playwright automation (launch a browser server-side, fill the form, hand a visible window to the human to submit) was the right mechanism — this was this phase's original framing. Actual: a backend-launched, CDP-driven browser carries a real automation fingerprint (`navigator.webdriver`, non-human interaction timing) that some ATS bot-detection systems specifically look for, regardless of how human-like the interaction pacing is made. Comparing against Simplify (a real tool solving the same problem) showed why it doesn't have this issue: it's a browser extension — a content script running in the user's own already-authenticated browser tab, never launched via an automation protocol at all, so there's no fingerprint to detect in the first place. Corrected by rewriting `specs/apply.md` around a Manifest V3 extension before implementation began, dropping backend Playwright and the Computer Use fallback entirely rather than layering stealth/evasion techniques onto the original mechanism. Full detail in `specs/apply.md`'s "Mistakes & corrections" section.

Phase 6 — Full Working Browser Extension: Resume Building, Upload & Answer Memory

Objective: Take the Phase 5 extension from "autofill known fields on detected ATS forms" to an end-to-end apply experience — build a tailored resume from a large source CV, get it into the form, and stop asking the user the same application questions twice.

Build:

Resume builder: given a large/canonical CV spanning many roles, build and store a structured resume that tailored versions derive from — reuse Phase 4's pgvector retrieval and data model rather than inventing a second one
Resume upload: extend the Phase 5 content scripts to handle file-upload fields (resume/CV attach), not just text/select autofill
In-extension tailoring: trigger Phase 4's tailoring agent against the detected job posting from within the extension, with the existing diff/approval step before a tailored resume is used to fill or attach
Answer memory: when a content script hits a free-text application question with no known profile-field mapping, prompt the user once, then store the question+answer keyed by normalized question text (not by ATS instance or job) so later applications reuse the answer instead of re-prompting
Event log entries for answer-memory hits/misses, consistent with Phase 5's apply-outcome logging; ambiguous question matches still escalate to the user rather than guessing

Blog post 7: "Closing the loop on apply automation — resume generation, uploads, and teaching the agent what it's already been told."

Phase 7 — Multimodal Agent: Interview Coaching

Objective: Extend the pattern to multimodal input/output and adaptive, stateful sessions.

Build:

Session state machine: ask → capture (video/audio) → transcribe → score against rubric → adapt next question
Separate the content-correctness evaluation from the delivery evaluation (pacing, filler words) — two distinct scoring passes, not one conflated prompt
Good place to demonstrate iterative prompt/rubric refinement using real session transcripts as eval data

Blog post 8: "Building a multimodal coaching loop — and using real sessions as an eval set."

Phase 8 — Capstone: Evaluations & Reflection

Objective: Close the series by demonstrating measurement, not just building.

Build:

Lightweight eval harness: does the search loop actually hit the 12-hour SLA in practice? What's the tailoring agent's before/after quality delta? Apply success rate by ATS type? How often does answer memory hit vs. re-prompt?
Retrospective on where Claude Code's plan mode caught mistakes early vs. where it didn't, and what that implies about reviewing agent-generated plans

Blog post 9 (capstone): "What agentic development actually looks like — specs, subagents, context and loop engineering, and how I measured whether any of it worked."

Notes on Sequencing
Don't skip Phase 0–1 even though they produce no user-facing feature — the spec-driven habit is what the whole series is trying to demonstrate, and it's much harder to retrofit onto Phase 3+ if skipped.
Each phase should start with an updated spec file and a plan-mode review before execution — this repetition across posts is intentional; it's the through-line of the series.
Keep a running "mistakes and corrections" log per phase (where the agent's first plan/output was wrong and how it was caught) — this is the most credible signal of true agentic competency for the blog, more than any single working feature.

## Future extension (post-Phase 8): Direct company career-site sources

Not part of the phases above — noted here so it isn't lost. After the capstone, a likely next unit: user supplies a list of target companies and the Search agent pulls jobs directly from each company's career site rather than through an aggregator (Remotive) or the generic per-token Greenhouse board config.

Two different costs depending on what's behind each company's career page:
- ATS-backed (Greenhouse/Lever/Workday) — cheap, extends the existing `JobSourceAdapter` pattern from Phase 3.
- Fully custom/self-hosted — expensive, closer to the Phase 5 apply-agent's ATS-fingerprinting/Playwright work than to Phase 3's simple polling adapters; also raises the ToS-scraping non-goal from `spec.md` §2.

Phase 3's search agent is being built with this in mind (adapter registry kept additive, fingerprinting/retry/matching kept adapter-agnostic, `source` kept as free text) specifically so this later extension doesn't require reworking the core loop — see `specs/search.md`'s "Future extensibility" section for detail.