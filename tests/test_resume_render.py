from app.schemas.resume_document import (
    EducationEntry,
    ExperienceEntry,
    ProjectEntry,
    ResumeDocument,
)
from app.services.resume_render import render_markdown, structured_diff, unified_diff


def _full_doc() -> ResumeDocument:
    return ResumeDocument(
        full_name="Jane Doe",
        headline="Software Engineer",
        summary="Experienced backend engineer.",
        skills=["Python", "SQL"],
        experience=[
            ExperienceEntry(
                company="Acme Corp",
                title="Senior Engineer",
                start="2020",
                end="2023",
                bullets=["Built the thing", "Scaled the thing"],
            )
        ],
        education=[
            EducationEntry(
                school="State University",
                degree="B.S. Computer Science",
                end="2019",
                details=["GPA 3.8"],
            )
        ],
        projects=[
            ProjectEntry(
                name="Cool Project",
                url="https://example.com",
                bullets=["Did a cool thing"],
            )
        ],
    )


def _minimal_doc() -> ResumeDocument:
    return ResumeDocument(
        full_name="Jane Doe",
        headline="Software Engineer",
        summary="",
        skills=[],
        experience=[],
        education=[],
        projects=[],
    )


def test_render_markdown_full_document_section_order():
    doc = _full_doc()
    md = render_markdown(doc)

    assert "# Jane Doe" in md
    assert "*Software Engineer*" in md
    assert "Experienced backend engineer." in md
    assert "## Skills" in md
    assert "## Experience" in md
    assert "## Education" in md
    assert "## Projects" in md

    name_idx = md.index("# Jane Doe")
    headline_idx = md.index("*Software Engineer*")
    summary_idx = md.index("Experienced backend engineer.")
    skills_idx = md.index("## Skills")
    experience_idx = md.index("## Experience")
    education_idx = md.index("## Education")
    projects_idx = md.index("## Projects")

    assert name_idx < headline_idx < summary_idx < skills_idx < experience_idx < education_idx < projects_idx

    assert "### Senior Engineer, Acme Corp (2020 - 2023)" in md
    assert "- Built the thing" in md
    assert "### B.S. Computer Science, State University (2019)" in md
    assert "### Cool Project (https://example.com)" in md


def test_render_markdown_skips_empty_sections():
    doc = _minimal_doc()
    md = render_markdown(doc)

    assert "## Projects" not in md
    assert "## Education" not in md
    assert "## Experience" not in md
    assert "## Skills" not in md
    assert "# Jane Doe" in md
    assert "*Software Engineer*" in md


def test_unified_diff_identical_documents_is_empty():
    doc = _full_doc()
    diff = unified_diff(doc, doc)

    add_lines = [line for line in diff.splitlines() if line.startswith("+") and not line.startswith("+++")]
    remove_lines = [line for line in diff.splitlines() if line.startswith("-") and not line.startswith("---")]

    assert add_lines == []
    assert remove_lines == []


def test_unified_diff_changed_summary():
    before = _full_doc()
    after = _full_doc().model_copy(update={"summary": "Now a staff engineer."})

    diff = unified_diff(before, after)

    assert any(
        line.startswith("-") and "Experienced backend engineer." in line for line in diff.splitlines()
    )
    assert any(
        line.startswith("+") and "Now a staff engineer." in line for line in diff.splitlines()
    )


def test_structured_diff_skills_added_and_removed():
    before = _full_doc()
    after = _full_doc().model_copy(update={"skills": ["Python", "Go"]})

    diff = structured_diff(before, after)

    assert diff["skills"]["added"] == ["Go"]
    assert diff["skills"]["removed"] == ["SQL"]
    assert diff["summary"] == {"before": before.summary, "after": after.summary}


def test_structured_diff_experience_bullets_changed_for_existing_company():
    before = _full_doc()
    after_experience = [
        ExperienceEntry(
            company="Acme Corp",
            title="Senior Engineer",
            start="2020",
            end="2023",
            bullets=["Built the thing", "Led a new initiative"],
        )
    ]
    after = _full_doc().model_copy(update={"experience": after_experience})

    diff = structured_diff(before, after)

    entry = next(e for e in diff["experience"] if e["company"] == "Acme Corp")
    assert entry["bullets_added"] == ["Led a new initiative"]
    assert entry["bullets_removed"] == ["Scaled the thing"]


def test_structured_diff_company_only_in_after_and_only_in_before():
    before = _full_doc()
    after_experience = before.experience + [
        ExperienceEntry(
            company="New Co",
            title="Staff Engineer",
            start="2023",
            end="Present",
            bullets=["Did new things"],
        )
    ]
    after = _full_doc().model_copy(update={"experience": after_experience})

    diff = structured_diff(before, after)

    new_co_entry = next(e for e in diff["experience"] if e["company"] == "New Co")
    assert new_co_entry["bullets_added"] == ["Did new things"]
    assert new_co_entry["bullets_removed"] == []

    before_only = before.model_copy(
        update={
            "experience": before.experience
            + [
                ExperienceEntry(
                    company="Old Co",
                    title="Junior Engineer",
                    start="2018",
                    end="2020",
                    bullets=["Did old things"],
                )
            ]
        }
    )
    after_without_old_co = _full_doc()

    diff2 = structured_diff(before_only, after_without_old_co)

    old_co_entry = next(e for e in diff2["experience"] if e["company"] == "Old Co")
    assert old_co_entry["bullets_added"] == []
    assert old_co_entry["bullets_removed"] == ["Did old things"]
