from __future__ import annotations
from pathlib import Path
from typing import Optional
import yaml
from pydantic import BaseModel, Field


# ── Pydantic models ──────────────────────────────────────────────────────────

class Header(BaseModel):
    name: str
    email: str
    linkedin: str = ""
    github: str = ""
    portfolio: str = ""


class Education(BaseModel):
    school: str
    degree: str
    location: str = ""
    dates: str = ""
    coursework: list[str] = Field(default_factory=list)


class Bullet(BaseModel):
    text: str
    tags: list[str] = Field(default_factory=list)
    # Injected at load time — not in the YAML
    source: str = ""


class Experience(BaseModel):
    company: str
    role: str
    location: str = ""
    dates: str = ""
    bullets: list[Bullet] = Field(default_factory=list)


class Project(BaseModel):
    name: str
    github: str = ""
    tags: list[str] = Field(default_factory=list)
    bullets: list[Bullet] = Field(default_factory=list)


class Skills(BaseModel):
    languages: list[str] = Field(default_factory=list)
    ml_ai: list[str] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)
    web: list[str] = Field(default_factory=list)
    rl_simulation: list[str] = Field(default_factory=list)
    robotics: list[str] = Field(default_factory=list)


class Certification(BaseModel):
    name: str
    issuer: str = ""


class ResumeData(BaseModel):
    header: Header
    education: list[Education] = Field(default_factory=list)
    experiences: list[Experience] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)
    skills: Skills = Field(default_factory=Skills)
    certifications: list[Certification] = Field(default_factory=list)


# ── Loader ───────────────────────────────────────────────────────────────────

def load_resume(path: str | Path) -> ResumeData:
    text = Path(path).read_text(encoding="utf-8")
    raw = yaml.safe_load(text)  # ## lines are valid YAML comments; pyyaml ignores them

    # Inject source context into bullets so downstream code always knows where a bullet came from
    for exp in raw.get("experiences", []):
        source = f"{exp['company']} — {exp['role']}"
        for b in exp.get("bullets", []):
            b["source"] = source

    for proj in raw.get("projects", []):
        source = proj["name"]
        for b in proj.get("bullets", []):
            b["source"] = source

    # skills dict may have extra/missing keys; build it flexibly
    raw_skills = raw.get("skills", {})
    skills = Skills(
        languages=raw_skills.get("languages", []),
        ml_ai=raw_skills.get("ml_ai", []),
        tools=raw_skills.get("tools", []),
        web=raw_skills.get("web", []),
        rl_simulation=raw_skills.get("rl_simulation", []),
        robotics=raw_skills.get("robotics", []),
    )

    return ResumeData(
        header=Header(**raw["header"]),
        education=[Education(**e) for e in raw.get("education", [])],
        experiences=[Experience(**e) for e in raw.get("experiences", [])],
        projects=[Project(**p) for p in raw.get("projects", [])],
        skills=skills,
        certifications=[Certification(**c) for c in raw.get("certifications", [])],
    )


# ── Query helpers ────────────────────────────────────────────────────────────

def get_all_bullets(resume: ResumeData) -> list[Bullet]:
    bullets: list[Bullet] = []
    for exp in resume.experiences:
        bullets.extend(exp.bullets)
    for proj in resume.projects:
        bullets.extend(proj.bullets)
    return bullets


def get_all_tags(resume: ResumeData) -> set[str]:
    tags: set[str] = set()
    for b in get_all_bullets(resume):
        tags.update(b.tags)
    for proj in resume.projects:
        tags.update(proj.tags)
    return tags


def get_skills_flat(resume: ResumeData) -> list[str]:
    s = resume.skills
    return (
        s.languages
        + s.ml_ai
        + s.tools
        + s.web
        + s.rl_simulation
        + s.robotics
    )
