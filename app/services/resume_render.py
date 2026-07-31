import difflib

from app.schemas.resume_document import ResumeDocument


def render_markdown(doc: ResumeDocument) -> str:
    lines: list[str] = []

    lines.append(f"# {doc.full_name}")
    lines.append(f"*{doc.headline}*")
    if doc.summary:
        lines.append("")
        lines.append(doc.summary)

    if doc.skills:
        lines.append("")
        lines.append("## Skills")
        lines.append(", ".join(doc.skills))

    if doc.experience:
        lines.append("")
        lines.append("## Experience")
        for entry in doc.experience:
            lines.append(f"### {entry.title}, {entry.company} ({entry.start} - {entry.end})")
            for bullet in entry.bullets:
                lines.append(f"- {bullet}")

    if doc.education:
        lines.append("")
        lines.append("## Education")
        for entry in doc.education:
            lines.append(f"### {entry.degree}, {entry.school} ({entry.end})")
            for detail in entry.details:
                lines.append(f"- {detail}")

    if doc.projects:
        lines.append("")
        lines.append("## Projects")
        for entry in doc.projects:
            header = f"### {entry.name}"
            if entry.url is not None:
                header += f" ({entry.url})"
            lines.append(header)
            for bullet in entry.bullets:
                lines.append(f"- {bullet}")

    return "\n".join(lines) + "\n"


def unified_diff(before: ResumeDocument, after: ResumeDocument) -> str:
    before_lines = render_markdown(before).splitlines(keepends=True)
    after_lines = render_markdown(after).splitlines(keepends=True)
    # keepends=True means each yielded line already ends in "\n" (or is the
    # trailing no-newline line), so joining with "" is correct; "\n".join
    # would double up every newline.
    diff = difflib.unified_diff(before_lines, after_lines, fromfile="before", tofile="after")
    return "".join(diff)


def structured_diff(before: ResumeDocument, after: ResumeDocument) -> dict:
    skills_added = [s for s in after.skills if s not in before.skills]
    skills_removed = [s for s in before.skills if s not in after.skills]

    before_by_company = {entry.company: entry for entry in before.experience}
    after_by_company = {entry.company: entry for entry in after.experience}

    companies: list[str] = []
    for entry in before.experience:
        if entry.company not in companies:
            companies.append(entry.company)
    for entry in after.experience:
        if entry.company not in companies:
            companies.append(entry.company)

    experience_diff = []
    for company in companies:
        before_entry = before_by_company.get(company)
        after_entry = after_by_company.get(company)

        before_bullets = before_entry.bullets if before_entry is not None else []
        after_bullets = after_entry.bullets if after_entry is not None else []

        bullets_added = [b for b in after_bullets if b not in before_bullets]
        bullets_removed = [b for b in before_bullets if b not in after_bullets]

        if bullets_added or bullets_removed:
            experience_diff.append(
                {
                    "company": company,
                    "bullets_added": bullets_added,
                    "bullets_removed": bullets_removed,
                }
            )

    return {
        "summary": {"before": before.summary, "after": after.summary},
        "skills": {"added": skills_added, "removed": skills_removed},
        "experience": experience_diff,
    }
