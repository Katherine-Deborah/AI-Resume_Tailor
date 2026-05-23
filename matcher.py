"""Session 3: Matcher / Selector — scores and selects resume chunks against a parsed JD."""

from __future__ import annotations
import json
import logging
import re
from pydantic import BaseModel
from jd_parser import ParsedJD
from resume_parser import (
    Bullet, Certification, Education, Experience, Header,
    Project, ResumeData, Skills, get_all_bullets,
)
from llm_provider import generate
from config import settings

logger = logging.getLogger(__name__)

# ── Scoring weights (tune in Session 7) ──────────────────────────────────────
TAG_WEIGHT = 0.35
LLM_WEIGHT = 0.65
SHORTLIST_FRACTION = 0.65
SHORTLIST_FLOOR = 20
LLM_BATCH_SIZE = 8

# ── Synonym / alias dictionary ────────────────────────────────────────────────
SKILL_ALIASES: dict[str, list[str]] = {
    "machine learning": ["ml"],
    "deep learning": ["ml", "pytorch", "tensorflow"],
    "computer vision": ["cv"],
    "reinforcement learning": ["rl"],
    "natural language processing": ["nlp"],
    "nlp": ["nlp"],
    "data pipelines": ["data", "mlops"],
    "data pipeline": ["data", "mlops"],
    "rest api": ["fastapi", "backend"],
    "rest apis": ["fastapi", "backend"],
    "kubernetes": ["docker", "mlops"],
    "k8s": ["docker", "mlops"],
    "docker": ["docker"],
    "pytorch": ["pytorch"],
    "tensorflow": ["tensorflow"],
    "jax": ["ml", "pytorch"],
    "react": ["frontend", "web"],
    "react.js": ["frontend", "web"],
    "node.js": ["backend", "web"],
    "nodejs": ["backend", "web"],
    "fastapi": ["fastapi", "backend"],
    "flask": ["backend"],
    "mlops": ["mlops"],
    "ml pipelines": ["mlops", "ml"],
    "sql": ["data"],
    "apache beam": ["data", "mlops"],
    "spark": ["data", "mlops"],
    "apache spark": ["data", "mlops"],
    "huggingface": ["nlp", "pytorch"],
    "hugging face": ["nlp", "pytorch"],
    "transformers": ["nlp", "pytorch"],
    "bert": ["nlp", "pytorch"],
    "llm": ["nlp", "ml"],
    "llms": ["nlp", "ml"],
    "rag": ["nlp", "ml"],
    "mlflow": ["mlops"],
    "kubeflow": ["mlops", "docker"],
    "aws": ["mlops", "tools"],
    "gcp": ["mlops", "tools"],
    "sagemaker": ["mlops"],
    "distributed training": ["ml", "pytorch"],
    "model serving": ["mlops", "ml"],
    "model deployment": ["mlops", "ml"],
    "inference optimization": ["ml", "mlops"],
    "autonomous": ["rl", "robotics"],
    "robotics": ["robotics"],
    "simulation": ["rl"],
    "reinforcement": ["rl"],
    "data engineering": ["data", "mlops"],
    "etl": ["data", "mlops"],
    "causal inference": ["data", "ml"],
    "a/b testing": ["data"],
    "statistics": ["data", "ml"],
    "recommendation": ["ml"],
    "recommendation system": ["ml"],
    "recsys": ["ml"],
    "graph neural": ["ml", "pytorch"],
    "generative ai": ["ml", "nlp"],
    "diffusion": ["ml", "cv"],
    "ci/cd": ["mlops", "tools"],
    "pandas": ["data", "ml"],
    "scikit-learn": ["ml"],
    "sklearn": ["ml"],
    "bigquery": ["data"],
    "hive": ["data"],
    "vector database": ["nlp", "ml"],
    "pinecone": ["nlp", "ml"],
    "perception": ["cv", "robotics"],
    "planning": ["rl", "robotics"],
    # Always keep these core ML skills even when not explicitly mentioned
    "machine learning engineer": ["ml", "pytorch", "tensorflow"],
    "training pipelines": ["ml", "mlops", "pytorch"],
    "model serving latency": ["ml", "mlops"],
    "production ml": ["ml", "mlops"],
    "self-driving": ["cv", "rl", "robotics"],
    "autonomous vehicles": ["cv", "rl", "robotics"],
    "neural network": ["ml", "pytorch", "tensorflow"],
    "neural networks": ["ml", "pytorch", "tensorflow"],
}


# ── Pydantic models ───────────────────────────────────────────────────────────

class ScoredBullet(BaseModel):
    bullet: Bullet
    tag_score: float = 0.0
    llm_score: int = 0
    combined_score: float = 0.0
    reasoning: str = ""


class TailoredContent(BaseModel):
    header: Header
    education: list[Education]
    certifications: list[Certification]
    experiences: list[Experience]
    projects: list[Project]
    skills: Skills
    scored_bullets: list[ScoredBullet]


# ── Internal helpers ──────────────────────────────────────────────────────────

def _strip_fences(text: str) -> str:
    return re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.DOTALL)


def _resolve_jd_tags(parsed_jd: ParsedJD) -> set[str]:
    """Expand JD terms to matching resume tag strings via SKILL_ALIASES + direct match."""
    jd_terms: set[str] = set()
    for lst in (parsed_jd.technical_skills, parsed_jd.domain_keywords, parsed_jd.ats_keywords):
        for term in lst:
            jd_terms.add(term.lower().strip())

    resolved: set[str] = set()
    for term in jd_terms:
        if term in SKILL_ALIASES:
            resolved.update(SKILL_ALIASES[term])
        for alias_key, alias_tags in SKILL_ALIASES.items():
            if alias_key in term or term in alias_key:
                resolved.update(alias_tags)
        resolved.add(term)

    return resolved


def _tag_score(bullet: Bullet, matched_tags: set[str]) -> float:
    """Return 0–1 overlap between bullet tags and resolved JD tags."""
    if not matched_tags or not bullet.tags:
        return 0.0
    bullet_tags = {t.lower() for t in bullet.tags}
    return len(bullet_tags & matched_tags) / len(matched_tags)


def _build_shortlist(all_scored: list[ScoredBullet]) -> list[ScoredBullet]:
    """Union of bullets with any tag overlap and the top-SHORTLIST_FRACTION by tag score."""
    n = len(all_scored)
    positive = {id(sb) for sb in all_scored if sb.tag_score > 0}
    top_n_ids = {
        id(sb)
        for sb in sorted(all_scored, key=lambda sb: sb.tag_score, reverse=True)[
            : max(int(n * SHORTLIST_FRACTION), SHORTLIST_FLOOR)
        ]
    }
    shortlist_ids = positive | top_n_ids
    return [sb for sb in all_scored if id(sb) in shortlist_ids]


def _jd_context_str(parsed_jd: ParsedJD) -> str:
    return (
        f"Role: {parsed_jd.job_title} at {parsed_jd.company}\n"
        f"Focus: {parsed_jd.role_focus}\n"
        f"Key requirements: {'; '.join(parsed_jd.hard_requirements[:3])}\n"
        f"ATS keywords: {', '.join(parsed_jd.ats_keywords[:10])}"
    )


def _llm_score_batch(
    bullets: list[ScoredBullet],
    jd_context: str,
) -> list[tuple[int, str]]:
    """Score a batch of bullets via LLM. Returns list of (score, reasoning)."""
    system_prompt = (settings.prompts_dir / "score_relevance.txt").read_text(encoding="utf-8")
    bullet_lines = "\n".join(f"[{i}] {sb.bullet.text}" for i, sb in enumerate(bullets))
    user_prompt = f"{jd_context}\n\nBullets to score:\n{bullet_lines}"

    try:
        raw = generate(system_prompt, user_prompt, temperature=0.1, json_mode=True)
        raw = _strip_fences(raw)
        data = json.loads(raw)
        results: list[tuple[int, str]] = [(5, "")] * len(bullets)
        for entry in data.get("scores", []):
            idx = entry.get("index", -1)
            if 0 <= idx < len(bullets):
                results[idx] = (int(entry.get("score", 5)), entry.get("reasoning", ""))
        return results
    except Exception as exc:
        logger.warning("LLM batch scoring failed (%s); assigning neutral scores (5)", exc)
        return [(5, "")] * len(bullets)


# ── Public API ────────────────────────────────────────────────────────────────

def match_bullets(parsed_jd: ParsedJD, resume: ResumeData) -> list[ScoredBullet]:
    """Two-pass scoring: tag pre-filter then LLM semantic scoring on the shortlist."""
    all_bullets = get_all_bullets(resume)
    matched_tags = _resolve_jd_tags(parsed_jd)
    logger.info("Resolved %d JD tags", len(matched_tags))

    # Pass 1: tag scoring for all bullets
    all_scored = [
        ScoredBullet(bullet=b, tag_score=_tag_score(b, matched_tags))
        for b in all_bullets
    ]

    # Pass 2: LLM scoring on shortlist only
    shortlist = _build_shortlist(all_scored)
    logger.info("Shortlist: %d / %d bullets going to LLM", len(shortlist), len(all_scored))

    jd_context = _jd_context_str(parsed_jd)
    for batch_start in range(0, len(shortlist), LLM_BATCH_SIZE):
        batch = shortlist[batch_start : batch_start + LLM_BATCH_SIZE]
        results = _llm_score_batch(batch, jd_context)
        for sb, (score, reasoning) in zip(batch, results):
            sb.llm_score = max(1, min(10, score))
            sb.reasoning = reasoning

    # Compute combined scores for all bullets (non-shortlisted keep llm_score=0)
    for sb in all_scored:
        sb.combined_score = TAG_WEIGHT * sb.tag_score + LLM_WEIGHT * (sb.llm_score / 10)

    return sorted(all_scored, key=lambda sb: sb.combined_score, reverse=True)


def select_resume_content(
    scored_bullets: list[ScoredBullet],
    parsed_jd: ParsedJD,
    resume: ResumeData,
    max_bullets_per_section: int = 3,
    max_projects: int = 5,
) -> TailoredContent:
    """Build TailoredContent: all experiences + top projects, bullets trimmed by score."""
    score_index: dict[tuple[str, str], float] = {
        (sb.bullet.text, sb.bullet.source): sb.combined_score
        for sb in scored_bullets
    }

    def bullet_score(b: Bullet) -> float:
        return score_index.get((b.text, b.source), 0.0)

    # All experiences, bullets re-sorted and trimmed
    selected_experiences = [
        exp.model_copy(update={
            "bullets": sorted(exp.bullets, key=bullet_score, reverse=True)[:max_bullets_per_section]
        })
        for exp in resume.experiences
    ]

    # Top N projects by mean bullet score, bullets re-sorted and trimmed
    def project_mean_score(proj: Project) -> float:
        if not proj.bullets:
            return 0.0
        return sum(bullet_score(b) for b in proj.bullets) / len(proj.bullets)

    ranked_projects = sorted(resume.projects, key=project_mean_score, reverse=True)
    selected_projects = [
        proj.model_copy(update={
            "bullets": sorted(proj.bullets, key=bullet_score, reverse=True)[:max_bullets_per_section]
        })
        for proj in ranked_projects[:max_projects]
    ]

    # Skills: keep if the skill name appears in JD text OR maps to a resolved tag
    jd_skill_text = " ".join(
        parsed_jd.technical_skills + parsed_jd.ats_keywords + parsed_jd.domain_keywords
    ).lower()
    matched_tags = _resolve_jd_tags(parsed_jd)

    def skill_relevant(skill: str) -> bool:
        s = skill.lower()
        if s in jd_skill_text:
            return True
        # Word-level substring check against raw JD text
        for word in jd_skill_text.split():
            if len(word) > 2 and (word in s or s in word):
                return True
        # Check if skill name maps to any resolved JD tag (catches PyTorch via aliases)
        if s in matched_tags:
            return True
        if s in SKILL_ALIASES and set(SKILL_ALIASES[s]) & matched_tags:
            return True
        return False

    # Tier 1: skills directly matched by the JD
    tier1 = Skills(
        languages=[s for s in resume.skills.languages if skill_relevant(s)],
        ml_ai=[s for s in resume.skills.ml_ai if skill_relevant(s)],
        tools=[s for s in resume.skills.tools if skill_relevant(s)],
        web=[s for s in resume.skills.web if skill_relevant(s)],
        rl_simulation=[s for s in resume.skills.rl_simulation if skill_relevant(s)],
        robotics=[s for s in resume.skills.robotics if skill_relevant(s)],
    )

    # Tier 2: category expansion — if any skill in a category matched, include the rest of that
    # category so the skills section doesn't look artificially thin (renderer trims if needed).
    def _expand(full_list: list[str], tier1_list: list[str]) -> list[str]:
        if not tier1_list:
            return []
        tier1_set = set(tier1_list)
        return tier1_list + [s for s in full_list if s not in tier1_set]

    filtered_skills = Skills(
        languages=_expand(resume.skills.languages, tier1.languages),
        ml_ai=_expand(resume.skills.ml_ai, tier1.ml_ai),
        tools=_expand(resume.skills.tools, tier1.tools),
        web=_expand(resume.skills.web, tier1.web),
        rl_simulation=_expand(resume.skills.rl_simulation, tier1.rl_simulation),
        robotics=_expand(resume.skills.robotics, tier1.robotics),
    )

    return TailoredContent(
        header=resume.header,
        education=resume.education,
        certifications=resume.certifications,
        experiences=selected_experiences,
        projects=selected_projects,
        skills=filtered_skills,
        scored_bullets=scored_bullets,
    )
