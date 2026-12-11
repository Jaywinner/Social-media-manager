"""Persona loading and LLM-driven CV tailoring."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

from .llm import LLMClient
from .models import Job


class Experience(BaseModel):
    model_config = ConfigDict(extra="ignore")

    title: str = ""
    company: str = ""
    start: str = ""
    end: str = ""
    location: str = ""
    bullets: list[str] = Field(default_factory=list)


class Persona(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = "Freelancer"
    headline: str = ""
    location: str = ""
    timezone: str = ""
    email: str = ""
    phone: str = ""
    website: str = ""
    linkedin: str = ""
    github: str = ""
    portfolio: str = ""
    summary: str = ""
    availability: str = ""
    hourly_rate: str = ""
    preferred_roles: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)
    services: list[str] = Field(default_factory=list)
    experience: list[Experience] = Field(default_factory=list)
    education: list[dict[str, Any]] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    achievements: list[str] = Field(default_factory=list)


def load_persona(persona_dir: str | Path) -> Persona:
    path = Path(persona_dir)
    if path.is_dir():
        path = path / "profile.yaml"
    if not path.exists():
        raise FileNotFoundError(f"Persona profile not found: {path}")
    data = yaml.safe_load(path.read_text()) or {}
    return Persona.model_validate(data)


def load_voice(persona_dir: str | Path) -> str:
    path = Path(persona_dir) / "voice.md"
    return path.read_text() if path.exists() else ""


def load_base_cv(persona_dir: str | Path) -> str:
    path = Path(persona_dir) / "cv_base.md"
    if path.exists():
        return path.read_text()
    return render_master_cv(load_persona(persona_dir))


def render_master_cv(persona: Persona) -> str:
    """Render a master CV in markdown from the structured persona."""
    lines: list[str] = [f"# {persona.name}", "", f"**{persona.headline}**", ""]
    contact = " · ".join(x for x in [persona.location, persona.email, persona.phone] if x)
    if contact:
        lines.append(contact)
    links = " · ".join(
        f"[{label}]({url})"
        for label, url in [("Portfolio", persona.portfolio), ("LinkedIn", persona.linkedin)]
        if url
    )
    if links:
        lines.append(links)
    lines += ["", "## Summary", "", persona.summary.strip(), "", "## Core skills", ""]
    lines += [f"- {s}" for s in persona.skills]
    lines += ["", "## Experience", ""]
    for exp in persona.experience:
        period = " – ".join(x for x in [exp.start, exp.end] if x)
        header = f"### {exp.title} — {exp.company} ({period}"
        header += f", {exp.location})" if exp.location else ")"
        lines += [header, ""]
        lines += [f"- {b}" for b in exp.bullets]
        lines.append("")
    if persona.education:
        lines += ["## Education", ""]
        for edu in persona.education:
            period = " – ".join(x for x in [str(edu.get("start", "")), str(edu.get("end", ""))] if x)
            lines.append(f"**{edu.get('degree', '')}** — {edu.get('school', '')} ({period})")
        lines.append("")
    if persona.certifications:
        lines += ["## Certifications", ""] + [f"- {c}" for c in persona.certifications] + [""]
    if persona.achievements:
        lines += ["## Selected achievements", ""] + [f"- {a}" for a in persona.achievements] + [""]
    return "\n".join(lines).strip() + "\n"


def profile_summary(persona: Persona) -> str:
    """Compact machine-readable summary of the persona for prompts."""
    exp = "; ".join(f"{e.title} at {e.company} ({e.start}-{e.end})" for e in persona.experience)
    return (
        f"Name: {persona.name}\n"
        f"Headline: {persona.headline}\n"
        f"Location: {persona.location}\n"
        f"Skills: {', '.join(persona.skills)}\n"
        f"Tools: {', '.join(persona.tools)}\n"
        f"Languages: {', '.join(persona.languages)}\n"
        f"Services: {', '.join(persona.services)}\n"
        f"Availability: {persona.availability}\n"
        f"Rate: {persona.hourly_rate}\n"
        f"Experience: {exp}\n"
    )


CV_TAILOR_SYSTEM = """You are an expert CV writer and ATS specialist.
You rewrite an existing CV so it is tailored to one specific job posting.

Hard rules:
- NEVER invent experience, employers, dates, metrics, or skills. Only re-frame
  and re-order facts that already exist in the base CV.
- Mirror the job's real keywords and terminology where the candidate genuinely
  has that experience (helps ATS matching).
- Lead with the most relevant experience and achievements for this role.
- Keep it truthful, concise and skimmable: one page where possible.
- Output GitHub-flavoured Markdown only. No commentary, no code fences.
- Keep a clear contact header, then Summary, Core skills, Experience,
  Education, Certifications.
"""


def tailor_cv(llm: LLMClient, persona: Persona, base_cv: str, job: Job) -> str:
    job_block = (
        f"Job title: {job.title}\nCompany: {job.company}\nLocation: {job.location}\n"
        f"Description:\n{job.description}\n\nRequirements:\n"
        + "\n".join(f"- {r}" for r in job.requirements)
    )
    user = (
        f"## Base CV\n\n{base_cv}\n\n## Target job\n\n{job_block}\n\n"
        "Rewrite the CV as Markdown, tailored to this job. Keep it truthful."
    )
    return llm.complete(CV_TAILOR_SYSTEM, user, temperature=0.3, max_tokens=2200).strip()


COVER_LETTER_SYSTEM = """You write short, specific cover letters for freelance
social media roles. Follow the voice guide exactly. Max 180 words, 3 short
paragraphs: (1) why this role and company, (2) the most relevant proof with
real numbers from the CV, (3) a clear next step. No invented facts. Output
plain text only, starting with a greeting and ending with the candidate's name.
Never add commentary, word counts, notes or explanations about the letter.
"""


_COVER_COMMENTARY_RE = re.compile(r"\n+-{3,}[ \t]*\n.*$", re.S)
_COVER_NOTE_RE = re.compile(r"^[*_]{0,2}\(.*\)[*_]{0,2}$", re.S)


def _strip_cover_notes(text: str) -> str:
    """Drop trailing notes the model likes to append after the signature."""
    text = _COVER_COMMENTARY_RE.sub("", text or "").strip()
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    while paragraphs and _COVER_NOTE_RE.match(paragraphs[-1]):
        paragraphs.pop()
    return "\n\n".join(paragraphs).strip()


def write_cover_letter(llm: LLMClient, persona: Persona, voice: str, job: Job) -> str:
    user = (
        f"## Voice guide\n{voice}\n\n## Candidate\n{profile_summary(persona)}\n\n"
        f"## Job\nTitle: {job.title}\nCompany: {job.company}\nDescription:\n{job.description}\n\n"
        "Write the cover letter."
    )
    text = llm.complete(COVER_LETTER_SYSTEM, user, temperature=0.5, max_tokens=600).strip()
    return _strip_cover_notes(text)
