from pydantic import BaseModel


class ExperienceEntry(BaseModel):
    company: str
    title: str
    start: str
    end: str
    bullets: list[str]


class EducationEntry(BaseModel):
    school: str
    degree: str
    end: str
    details: list[str]


class ProjectEntry(BaseModel):
    name: str
    url: str | None
    bullets: list[str]


class ResumeDocument(BaseModel):
    full_name: str
    headline: str
    summary: str
    skills: list[str]
    experience: list[ExperienceEntry]
    education: list[EducationEntry]
    projects: list[ProjectEntry]
