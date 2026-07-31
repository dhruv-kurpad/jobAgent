"""One-off comparison of naive vs retrieval-mode tailoring on a fixture JD.

Requires ANTHROPIC_API_KEY and VOYAGE_API_KEY set (e.g. via `.env`) and the
dev Postgres reachable at DATABASE_URL (docker compose up -d db; alembic
upgrade head). Writes evals/out/tailoring_compare.json and .md.

Run: .venv/bin/python evals/tailoring_compare.py
"""

import asyncio
import json
import sys
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import async_session_factory
from app.models import Job, Profile, User
from app.schemas.resume_document import ResumeDocument
from app.seed import seed_if_needed
from app.services.embeddings import VoyageEmbeddingClient
from app.services.llm import AnthropicLLMClient
from app.services.resume_ingest import ingest_resume
from app.services.resume_parser import parse_resume
from app.services.resume_render import structured_diff, unified_diff
from app.services.tailoring import tailor_resume

REPO_ROOT = Path(__file__).resolve().parent.parent
RESUME_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "resume.md"
JD_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "job_description.txt"
OUT_DIR = REPO_ROOT / "evals" / "out"

JOB_FINGERPRINT = "eval-fixture-staff-backend-engineer"


def _check_env() -> None:
    """Fail loud, before touching the DB, if required API keys are missing."""
    settings = get_settings()
    missing = []
    if not settings.anthropic_api_key:
        missing.append("ANTHROPIC_API_KEY")
    if not settings.voyage_api_key:
        missing.append("VOYAGE_API_KEY")
    if missing:
        names = " and ".join(missing)
        verb = "is" if len(missing) == 1 else "are"
        print(
            f"ERROR: {names} {verb} not set. Set {'it' if len(missing) == 1 else 'them'} "
            "in your environment or `.env` (see `.env.example`) before running this script.",
            file=sys.stderr,
        )
        sys.exit(1)


async def _get_profile_and_user(session: AsyncSession) -> tuple[Profile, User]:
    result = await session.execute(select(Profile, User).join(User, Profile.user_id == User.id))
    row = result.first()
    if row is None:
        # seed_if_needed() should have created this pairing already.
        raise RuntimeError("No profile found even after seed_if_needed()")
    return row


async def _get_or_create_job(session: AsyncSession, description: str) -> Job:
    stmt = select(Job).where(Job.fingerprint == JOB_FINGERPRINT)
    job = (await session.execute(stmt)).scalar_one_or_none()
    if job is not None:
        return job

    job = Job(
        external_id="eval-fixture-staff-backend-engineer",
        source="eval",
        title="Staff Backend Engineer, Platform",
        company="Fixture Co",
        location="Remote",
        is_remote=True,
        url="https://example.com/jobs/eval-fixture-staff-backend-engineer",
        description=description,
        fingerprint=JOB_FINGERPRINT,
        raw={},
    )
    session.add(job)
    await session.commit()
    return job


def _summary_row(mode: str, meta: dict) -> dict:
    return {
        "mode": mode,
        "latency_ms": meta.get("latency_ms"),
        "input_tokens": meta.get("input_tokens"),
        "output_tokens": meta.get("output_tokens"),
        "estimated_cost_usd": meta.get("estimated_cost_usd") or 0.0,
        "chunks_used": len(meta.get("retrieved_chunk_ids") or []),
    }


def _qualitative_note(mode_label: str, sd: dict) -> str:
    skills_added = sd["skills"]["added"] or "none"
    skills_removed = sd["skills"]["removed"] or "none"
    companies_touched = [entry["company"] for entry in sd["experience"]] or "none"
    summary_changed = sd["summary"]["before"] != sd["summary"]["after"]
    return (
        f"- **{mode_label}**: summary changed={summary_changed}; "
        f"skills added={skills_added}, removed={skills_removed}; "
        f"experience bullets touched for: {companies_touched}"
    )


def _render_markdown_report(
    job_id: str, fixture_jd: str, retrieval: dict, naive: dict
) -> str:
    rows = [
        _summary_row("retrieval", retrieval["generation_meta"]),
        _summary_row("naive", naive["generation_meta"]),
    ]

    lines: list[str] = []
    lines.append("# Tailoring comparison: retrieval vs naive")
    lines.append("")
    lines.append(f"Job ID: `{job_id}`")
    lines.append("")
    lines.append("## Summary")
    lines.append("")
    lines.append(
        "| mode | latency_ms | input_tokens | output_tokens | estimated_cost_usd | chunks used |"
    )
    lines.append("|---|---|---|---|---|---|")
    for row in rows:
        lines.append(
            f"| {row['mode']} | {row['latency_ms']} | {row['input_tokens']} | "
            f"{row['output_tokens']} | {row['estimated_cost_usd']:.6f} | {row['chunks_used']} |"
        )
    lines.append("")

    for label, result in (("Retrieval", retrieval), ("Naive", naive)):
        lines.append(f"## {label} diff (vs baseline)")
        lines.append("")
        lines.append("```diff")
        lines.append(result["unified_diff"].rstrip("\n"))
        lines.append("```")
        lines.append("")

    lines.append("## Qualitative notes")
    lines.append("")
    lines.append(_qualitative_note("Retrieval", retrieval["structured_diff"]))
    lines.append(_qualitative_note("Naive", naive["structured_diff"]))
    lines.append("")

    return "\n".join(lines)


async def main() -> None:
    _check_env()

    async with async_session_factory() as session:
        await seed_if_needed(session)
        profile, _user = await _get_profile_and_user(session)

        resume_text = RESUME_FIXTURE.read_text()
        baseline_doc = parse_resume("resume.md", None, resume_text)
        embedding_client = VoyageEmbeddingClient()
        await ingest_resume(session, profile.id, baseline_doc, embedding_client)

        jd_text = JD_FIXTURE.read_text()
        job = await _get_or_create_job(session, jd_text)

        llm_client = AnthropicLLMClient()

        retrieval_version = await tailor_resume(
            session,
            profile=profile,
            job=job,
            mode="retrieval",
            top_k=8,
            embedding_client=embedding_client,
            llm_client=llm_client,
        )
        naive_version = await tailor_resume(
            session,
            profile=profile,
            job=job,
            mode="naive",
            top_k=8,
            embedding_client=embedding_client,
            llm_client=llm_client,
        )

        job_id = str(job.id)

    def _build_result(version) -> dict:
        doc = ResumeDocument.model_validate(version.content)
        return {
            "generation_meta": version.generation_meta,
            "content": version.content,
            "unified_diff": unified_diff(baseline_doc, doc),
            "structured_diff": structured_diff(baseline_doc, doc),
        }

    retrieval_result = _build_result(retrieval_version)
    naive_result = _build_result(naive_version)

    OUT_DIR.mkdir(parents=True, exist_ok=True)

    json_payload = {
        "job_id": job_id,
        "fixture_jd": jd_text,
        "retrieval": {
            "generation_meta": retrieval_result["generation_meta"],
            "content": retrieval_result["content"],
            "structured_diff": retrieval_result["structured_diff"],
        },
        "naive": {
            "generation_meta": naive_result["generation_meta"],
            "content": naive_result["content"],
            "structured_diff": naive_result["structured_diff"],
        },
    }

    json_path = OUT_DIR / "tailoring_compare.json"
    json_path.write_text(json.dumps(json_payload, indent=2, default=str))

    md_path = OUT_DIR / "tailoring_compare.md"
    md_path.write_text(_render_markdown_report(job_id, jd_text, retrieval_result, naive_result))

    retrieval_meta = retrieval_result["generation_meta"]
    naive_meta = naive_result["generation_meta"]
    print("Wrote:")
    print(f"  {json_path}")
    print(f"  {md_path}")
    print("")
    print(
        f"retrieval: latency_ms={retrieval_meta.get('latency_ms')} "
        f"cost_usd={retrieval_meta.get('estimated_cost_usd')} "
        f"chunks={len(retrieval_meta.get('retrieved_chunk_ids') or [])}"
    )
    print(
        f"naive:     latency_ms={naive_meta.get('latency_ms')} "
        f"cost_usd={naive_meta.get('estimated_cost_usd')}"
    )


if __name__ == "__main__":
    asyncio.run(main())
