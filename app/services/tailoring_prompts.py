from app.models import Job, Profile, ResumeChunk
from app.schemas.resume_document import ResumeDocument
from app.services.resume_render import render_markdown

PROMPT_VERSION = "tailor.v1"

_SYSTEM_PREAMBLE = (
    "You are a resume tailoring assistant. Given a candidate's background and a job "
    "description, produce a tailored resume as a ResumeDocument. Tailor emphasis, "
    "ordering, and phrasing to the job description, but preserve factual accuracy: "
    "never invent experience, employers, titles, dates, or skills that are not "
    "supported by the material provided."
)


def build_retrieval_prompt(
    profile: Profile, chunks: list[ResumeChunk], job: Job
) -> tuple[str, str]:
    system = _SYSTEM_PREAMBLE

    profile_lines = [f"Full name: {profile.full_name}"]
    if profile.links:
        profile_lines.append(f"Links: {profile.links}")

    chunk_lines = []
    for chunk in chunks:
        chunk_lines.append(f"[{chunk.section}]\n{chunk.content}")

    user = (
        "## Candidate\n"
        + "\n".join(profile_lines)
        + "\n\n## Relevant resume material\n"
        + "\n\n".join(chunk_lines)
        + "\n\n## Job description\n"
        + job.description
        + "\n\nProduce a tailored resume as a ResumeDocument."
    )
    return system, user


def build_naive_prompt(profile: Profile, baseline: ResumeDocument, job: Job) -> tuple[str, str]:
    system = _SYSTEM_PREAMBLE

    baseline_markdown = render_markdown(baseline)

    user = (
        "## Candidate's current resume\n"
        + baseline_markdown
        + "\n## Job description\n"
        + job.description
        + "\n\nProduce a tailored resume as a ResumeDocument."
    )
    return system, user
