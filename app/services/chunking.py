"""Split a ResumeDocument into retrievable chunks.

One chunk per experience/education/projects *entry* (header + that entry's
bullets templated together) — this naturally satisfies "short enough to be
one chunk" without a numeric threshold. skills/summary are each a single
chunk (whole section) when present.
"""

import hashlib
from dataclasses import dataclass

from app.schemas.resume_document import ResumeDocument


@dataclass(frozen=True)
class ChunkDraft:
    section: str
    content: str
    content_hash: str


def chunk_document(doc: ResumeDocument) -> list[ChunkDraft]:
    drafts: list[ChunkDraft] = []

    if doc.summary.strip():
        drafts.append(_draft("summary", doc.summary))

    if doc.skills:
        drafts.append(_draft("skills", ", ".join(doc.skills)))

    for entry in doc.experience:
        header = f"{entry.company} — {entry.title} ({entry.start} – {entry.end})"
        content = "\n".join([header, *(f"- {b}" for b in entry.bullets)])
        drafts.append(_draft("experience", content))

    for entry in doc.education:
        header = f"{entry.school} — {entry.degree} ({entry.end})"
        content = "\n".join([header, *(f"- {d}" for d in entry.details)])
        drafts.append(_draft("education", content))

    for entry in doc.projects:
        header = f"{entry.name} ({entry.url or ''})"
        content = "\n".join([header, *(f"- {b}" for b in entry.bullets)])
        drafts.append(_draft("project", content))

    return drafts


def _draft(section: str, content: str) -> ChunkDraft:
    normalized = content.strip()
    content_hash = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    return ChunkDraft(section=section, content=normalized, content_hash=content_hash)
