"""Session 2: JD Parser — extracts structured requirements from raw job description text."""

from __future__ import annotations
import re
import logging
from typing import Literal
from pydantic import BaseModel, Field, ValidationError
from config import settings
from llm_provider import generate

logger = logging.getLogger(__name__)

# Tagline fragments to strip from ats_keywords after parsing.
# These are marketing/mission phrases that ATS systems don't filter on.
_TAGLINE_FRAGMENTS = [
    "ai-powered pathology",
    "patient outcomes",
    "improving patient",
    "improve patient",
    "making the world",
    "revolutionizing",
    "changing the world",
    "transforming healthcare",
    "transforming the",
    "mission is to",
    "our mission",
    "better place",
    "diagnose and treat",
    "cure disease",
    "fight cancer",
]


class ParsedJD(BaseModel):
    job_title: str = ""
    company: str = ""
    seniority_level: Literal["entry", "mid", "senior", "staff", "principal", "unknown"] = "unknown"
    hard_requirements: list[str] = Field(default_factory=list)
    soft_requirements: list[str] = Field(default_factory=list)
    technical_skills: list[str] = Field(default_factory=list)
    domain_keywords: list[str] = Field(default_factory=list)
    action_verbs: list[str] = Field(default_factory=list)
    ats_keywords: list[str] = Field(default_factory=list)
    role_focus: str = ""


def _strip_fences(text: str) -> str:
    """Remove ```json ... ``` or ``` ... ``` wrappers that LLMs sometimes emit."""
    return re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.DOTALL)


def _filter_taglines(keywords: list[str]) -> list[str]:
    """Remove marketing taglines and mission-statement phrases from an ATS keyword list."""
    filtered = []
    for kw in keywords:
        kw_lower = kw.lower()
        if any(frag in kw_lower for frag in _TAGLINE_FRAGMENTS):
            logger.debug("Tagline filter: removed %r from ats_keywords", kw)
            continue
        filtered.append(kw)
    return filtered


def parse_jd(raw_text: str) -> ParsedJD:
    system_prompt = (settings.prompts_dir / "parse_jd.txt").read_text(encoding="utf-8")

    raw = generate(system_prompt, raw_text, temperature=0.2, json_mode=True)
    raw = _strip_fences(raw)

    try:
        jd = ParsedJD.model_validate_json(raw)
    except (ValidationError, ValueError) as exc:
        logger.warning("JD parse failed on first attempt (%s), retrying with fix prompt", exc)
        fix_prompt = (
            "The JSON you returned did not match the required schema. "
            "Fix it and return only valid JSON with no commentary:\n\n" + raw
        )
        raw2 = generate(system_prompt, fix_prompt, temperature=0.1, json_mode=True)
        raw2 = _strip_fences(raw2)
        jd = ParsedJD.model_validate_json(raw2)

    jd = jd.model_copy(update={"ats_keywords": _filter_taglines(jd.ats_keywords)})
    return jd
