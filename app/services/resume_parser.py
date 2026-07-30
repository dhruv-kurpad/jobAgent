"""Parse an uploaded resume (pdf/docx/md/txt) or raw text into a ResumeDocument.

Section detection: markdown `#`/`##`/`###` headings are recognized directly;
for other formats, a standalone line matching one of the known section names
(case-insensitive) starts a new section. Content before the first recognized
section heading is treated as the summary.

Within experience/education/projects, each non-bullet line starts a new entry;
subsequent `-`/`*` lines are that entry's bullets. Entry header lines follow
the convention `{primary} — {secondary} (dates-or-url)`, e.g.:
    Acme Corp — Senior Engineer (2020-01 – present)
    State University — BS Computer Science (2017-05)
    Widget Tracker (https://github.com/example/widget)
A header that doesn't match this shape still produces an entry (with the
unmatched fields left blank) rather than being dropped.
"""

import re
from io import BytesIO

from docx import Document as DocxDocument
from pypdf import PdfReader

from app.errors import ValidationAppError
from app.schemas.resume_document import EducationEntry, ExperienceEntry, ProjectEntry, ResumeDocument

_SECTION_HEADERS = {
    "summary": "summary",
    "skills": "skills",
    "experience": "experience",
    "work experience": "experience",
    "employment": "experience",
    "education": "education",
    "projects": "projects",
}

_BULLET_RE = re.compile(r"^[-*]\s+(.*)$")
_MD_HEADING_RE = re.compile(r"^#{1,3}\s+(.*)$")
# Separators (" — " / " - ", and date ranges " – " / " - ") must be
# whitespace-bounded so they aren't confused with hyphens inside a date
# like "2021-03" (no surrounding whitespace there).
_EXPERIENCE_HEADER_RE = re.compile(
    r"^(?P<company>.+?)\s+[—-]\s+(?P<title>.+?)\s*\((?P<dates>[^)]*)\)\s*$"
)
_EDUCATION_HEADER_RE = re.compile(
    r"^(?P<school>.+?)\s+[—-]\s+(?P<degree>.+?)\s*\((?P<end>[^)]+)\)\s*$"
)
_PROJECT_HEADER_RE = re.compile(r"^(?P<name>.+?)\s*\((?P<url>[^)]*)\)\s*$")
_DATE_RANGE_RE = re.compile(r"\s+[–-]\s+")


def parse_resume(filename: str | None, raw_bytes: bytes | None, raw_text: str | None) -> ResumeDocument:
    text = raw_text if raw_text is not None else _extract_text(filename, raw_bytes)
    return _parse_text(text)


def _extract_text(filename: str | None, raw_bytes: bytes | None) -> str:
    if raw_bytes is None:
        raise ValidationAppError("No resume content provided")

    ext = filename.rsplit(".", 1)[-1].lower() if filename and "." in filename else ""
    if ext == "pdf":
        try:
            reader = PdfReader(BytesIO(raw_bytes))
            return "\n".join(page.extract_text() or "" for page in reader.pages)
        except Exception as exc:
            raise ValidationAppError("Could not parse PDF", status_code=422) from exc
    if ext == "docx":
        try:
            doc = DocxDocument(BytesIO(raw_bytes))
            return "\n".join(p.text for p in doc.paragraphs)
        except Exception as exc:
            raise ValidationAppError("Could not parse DOCX", status_code=422) from exc
    if ext in ("md", "txt", ""):
        try:
            return raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValidationAppError("Could not decode file as UTF-8 text", status_code=422) from exc
    raise ValidationAppError(f"Unsupported file extension: .{ext}", status_code=422)


def _strip_heading(line: str) -> str:
    m = _MD_HEADING_RE.match(line)
    return m.group(1) if m else line


def _match_section_heading(line: str) -> str | None:
    return _SECTION_HEADERS.get(_strip_heading(line).strip().lower())


def _parse_text(text: str) -> ResumeDocument:
    lines = text.splitlines()

    full_name = ""
    headline = ""
    idx = 0
    for idx, line in enumerate(lines):
        if line.strip():
            full_name = _strip_heading(line).strip()
            break
    for idx, line in enumerate(lines[idx + 1 :], start=idx + 1):
        if line.strip():
            headline = _strip_heading(line).strip()
            break
    body_lines = lines[idx + 1 :]

    sections: dict[str, list[str]] = {"summary": []}
    current = "summary"
    for line in body_lines:
        heading = _match_section_heading(line)
        if heading is not None:
            current = heading
            sections.setdefault(current, [])
            continue
        sections.setdefault(current, []).append(line)

    return ResumeDocument(
        full_name=full_name,
        headline=headline,
        summary="\n".join(sections.get("summary", [])).strip(),
        skills=_parse_skills(sections.get("skills", [])),
        experience=_parse_entries(sections.get("experience", []), _parse_experience_entry),
        education=_parse_entries(sections.get("education", []), _parse_education_entry),
        projects=_parse_entries(sections.get("projects", []), _parse_project_entry),
    )


def _parse_skills(lines: list[str]) -> list[str]:
    skills: list[str] = []
    for line in lines:
        if not line.strip():
            continue
        bullet_match = _BULLET_RE.match(line.strip())
        content = bullet_match.group(1) if bullet_match else line
        skills.extend(s.strip() for s in content.split(",") if s.strip())
    return skills


def _parse_entries(section_lines: list[str], entry_parser) -> list:
    entries = []
    current_header: str | None = None
    current_bullets: list[str] = []

    for line in section_lines:
        if not line.strip():
            continue
        bullet_match = _BULLET_RE.match(line.strip())
        if bullet_match:
            current_bullets.append(bullet_match.group(1).strip())
            continue
        if current_header is not None:
            entries.append(entry_parser(current_header, current_bullets))
        current_header = _strip_heading(line).strip()
        current_bullets = []

    if current_header is not None:
        entries.append(entry_parser(current_header, current_bullets))

    return entries


def _split_date_range(dates: str) -> tuple[str, str]:
    parts = _DATE_RANGE_RE.split(dates.strip(), maxsplit=1)
    if len(parts) == 2:
        return parts[0].strip(), parts[1].strip()
    return dates.strip(), ""


def _parse_experience_entry(header: str, bullets: list[str]) -> ExperienceEntry:
    m = _EXPERIENCE_HEADER_RE.match(header)
    if m:
        start, end = _split_date_range(m.group("dates"))
        return ExperienceEntry(
            company=m.group("company").strip(),
            title=m.group("title").strip(),
            start=start,
            end=end,
            bullets=bullets,
        )
    return ExperienceEntry(company=header, title="", start="", end="", bullets=bullets)


def _parse_education_entry(header: str, bullets: list[str]) -> EducationEntry:
    m = _EDUCATION_HEADER_RE.match(header)
    if m:
        return EducationEntry(
            school=m.group("school").strip(),
            degree=m.group("degree").strip(),
            end=m.group("end").strip(),
            details=bullets,
        )
    return EducationEntry(school=header, degree="", end="", details=bullets)


def _parse_project_entry(header: str, bullets: list[str]) -> ProjectEntry:
    m = _PROJECT_HEADER_RE.match(header)
    if m:
        url = m.group("url").strip() or None
        return ProjectEntry(name=m.group("name").strip(), url=url, bullets=bullets)
    return ProjectEntry(name=header, url=None, bullets=bullets)
