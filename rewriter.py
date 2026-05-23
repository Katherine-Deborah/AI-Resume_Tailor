"""Session 4: Rewriter — rewrites selected resume bullets to maximize ATS match."""

from __future__ import annotations
import json
import logging
import re
from pydantic import BaseModel
from jd_parser import ParsedJD
from resume_parser import Bullet, ResumeData
from matcher import TailoredContent, SKILL_ALIASES
from llm_provider import generate
from config import settings

logger = logging.getLogger(__name__)

REWRITE_BATCH_SIZE = 3
ATS_COVERAGE_THRESHOLD = 0.70
VALID_LEVELS = {"conservative", "moderate", "aggressive"}


# ── Pydantic models ───────────────────────────────────────────────────────────

class RewrittenBullet(BaseModel):
    original: str
    rewritten: str
    keywords_added: list[str]
    confidence: float           # 0.0–1.0
    honesty_flag: bool          # True = rewrite stretches the truth
    relevance_tier: str = "medium"  # high / medium / low — set by rewrite_content, not LLM


class ATSCoverageReport(BaseModel):
    total_keywords: int
    covered: int
    coverage_pct: float     # 0.0–1.0
    missing: list[str]
    suggestion: str         # non-empty if coverage_pct < threshold


class FitGapReport(BaseModel):
    true_gaps: list[str]   # missing AND not present anywhere in the master resume
    buried: list[str]      # missing BUT found somewhere in master resume (selection miss)


# ── Internal helpers ──────────────────────────────────────────────────────────

def _strip_fences(text: str) -> str:
    return re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.DOTALL)


def _jd_context_str(parsed_jd: ParsedJD) -> str:
    return (
        f"Role: {parsed_jd.job_title} at {parsed_jd.company}\n"
        f"Focus: {parsed_jd.role_focus}\n"
        f"Key requirements: {'; '.join(parsed_jd.hard_requirements[:3])}\n"
        f"ATS keywords: {', '.join(parsed_jd.ats_keywords[:12])}"
    )


def _load_system_prompt() -> str:
    return (settings.prompts_dir / "rewrite_bullet.txt").read_text(encoding="utf-8")


def _parse_rewrite_response(raw: str, originals: list[str]) -> list[RewrittenBullet]:
    """Parse LLM batch response. Missing indices fall back to identity rewrites."""
    try:
        data = json.loads(_strip_fences(raw))
        results: list[RewrittenBullet | None] = [None] * len(originals)
        for entry in data.get("bullets", []):
            idx = entry.get("index", -1)
            if 0 <= idx < len(originals):
                results[idx] = RewrittenBullet(
                    original=originals[idx],
                    rewritten=entry.get("rewritten", originals[idx]),
                    keywords_added=entry.get("keywords_added", []),
                    confidence=float(entry.get("confidence", 0.5)),
                    honesty_flag=bool(entry.get("honesty_flag", False)),
                )
        # Fill any slots the LLM skipped
        for i, r in enumerate(results):
            if r is None:
                logger.warning("LLM skipped bullet index %d; using original", i)
                results[i] = RewrittenBullet(
                    original=originals[i],
                    rewritten=originals[i],
                    keywords_added=[],
                    confidence=0.0,
                    honesty_flag=False,
                )
        return results  # type: ignore[return-value]
    except Exception as exc:
        logger.warning("Rewrite response parse failed (%s); returning identity rewrites", exc)
        return [
            RewrittenBullet(original=o, rewritten=o, keywords_added=[], confidence=0.0, honesty_flag=False)
            for o in originals
        ]


def _score_to_tier(combined_score: float) -> str:
    if combined_score >= 0.5:
        return "high"
    if combined_score >= 0.2:
        return "medium"
    return "low"


def _build_user_prompt(
    bullets: list[str],
    level: str,
    jd_context: str,
    relevance_tiers: list[str] | None = None,
    inject_keywords: list[str] | None = None,
) -> str:
    tiers = relevance_tiers or ["medium"] * len(bullets)
    bullet_lines = "\n".join(
        f"[{i}] [relevance: {tiers[i]}] {b}" for i, b in enumerate(bullets)
    )
    prompt = f"Aggressiveness: {level}\n\nJob context:\n{jd_context}\n\nBullets to rewrite:\n{bullet_lines}"
    if inject_keywords:
        prompt += (
            f"\n\nMissing ATS keywords — naturally incorporate where they fit in high-relevance bullets: "
            f"{', '.join(inject_keywords)}"
        )
    return prompt


def _rewrite_batch(
    bullets: list[str],
    parsed_jd: ParsedJD,
    level: str,
    system_prompt: str,
    jd_context: str,
    relevance_tiers: list[str] | None = None,
    inject_keywords: list[str] | None = None,
) -> list[RewrittenBullet]:
    """Rewrite a batch of bullets. Falls back to individual calls on exception."""
    user_prompt = _build_user_prompt(bullets, level, jd_context, relevance_tiers, inject_keywords)
    try:
        raw = generate(system_prompt, user_prompt, temperature=0.3, json_mode=True)
        return _parse_rewrite_response(raw, bullets)
    except Exception as exc:
        logger.warning("Batch rewrite failed (%s); falling back to individual calls", exc)
        results = []
        for i, b in enumerate(bullets):
            tier = [relevance_tiers[i]] if relevance_tiers else None
            individual_prompt = _build_user_prompt([b], level, jd_context, tier, inject_keywords)
            try:
                raw = generate(system_prompt, individual_prompt, temperature=0.3, json_mode=True)
                results.extend(_parse_rewrite_response(raw, [b]))
            except Exception as inner_exc:
                logger.warning("Individual rewrite failed (%s); using original", inner_exc)
                results.append(
                    RewrittenBullet(original=b, rewritten=b, keywords_added=[], confidence=0.0, honesty_flag=False)
                )
        return results


def _verify_aggressive(original: str, rewritten: str) -> bool:
    """
    Second-pass honesty check for aggressive rewrites.
    Returns True if the rewrite materially misrepresents the original.
    """
    system = (
        "You are a strict factual reviewer for resume content. "
        "Identify rewrites that add technologies, metrics, or achievements not present in the original."
    )
    user = (
        f"Original: {original}\n\n"
        f"Rewritten: {rewritten}\n\n"
        "Does this rewrite add technologies, metrics, or achievements that do NOT appear in the original? "
        'Answer JSON: {"concerns": true/false, "explanation": "one sentence"}'
    )
    try:
        raw = generate(system, user, temperature=0.1, json_mode=True)
        data = json.loads(_strip_fences(raw))
        return bool(data.get("concerns", False))
    except Exception as exc:
        logger.warning("Aggressive verification failed (%s); not flagging", exc)
        return False  # conservative default — don't flag on verification failure


# ── Public API ────────────────────────────────────────────────────────────────

def rewrite_bullet(
    original: str,
    parsed_jd: ParsedJD,
    level: str,
    relevance_tier: str = "medium",
    inject_keywords: list[str] | None = None,
) -> RewrittenBullet:
    """Rewrite a single bullet. level: 'conservative' | 'moderate' | 'aggressive'."""
    if level not in VALID_LEVELS:
        raise ValueError(f"level must be one of {VALID_LEVELS}, got {level!r}")
    system_prompt = _load_system_prompt()
    jd_context = _jd_context_str(parsed_jd)
    results = _rewrite_batch(
        [original], parsed_jd, level, system_prompt, jd_context,
        relevance_tiers=[relevance_tier], inject_keywords=inject_keywords,
    )
    result = results[0]
    if level == "aggressive" and not result.honesty_flag:
        if _verify_aggressive(original, result.rewritten):
            result = result.model_copy(update={"honesty_flag": True})
    return result


def rewrite_section(
    bullets: list[str],
    parsed_jd: ParsedJD,
    level: str,
    relevance_tiers: list[str] | None = None,
) -> list[RewrittenBullet]:
    """Rewrite multiple bullets in batches of 3. Aggressive mode adds a verification pass."""
    if level not in VALID_LEVELS:
        raise ValueError(f"level must be one of {VALID_LEVELS}, got {level!r}")
    if not bullets:
        return []

    system_prompt = _load_system_prompt()
    jd_context = _jd_context_str(parsed_jd)

    results: list[RewrittenBullet] = []
    for i in range(0, len(bullets), REWRITE_BATCH_SIZE):
        batch = bullets[i : i + REWRITE_BATCH_SIZE]
        batch_tiers = relevance_tiers[i : i + REWRITE_BATCH_SIZE] if relevance_tiers else None
        results.extend(_rewrite_batch(batch, parsed_jd, level, system_prompt, jd_context, batch_tiers))

    if level == "aggressive":
        verified = []
        for r in results:
            if not r.honesty_flag and _verify_aggressive(r.original, r.rewritten):
                verified.append(r.model_copy(update={"honesty_flag": True}))
            else:
                verified.append(r)
        return verified

    return results


def rewrite_content(
    tailored: TailoredContent,
    parsed_jd: ParsedJD,
    level: str,
) -> tuple[TailoredContent, list[RewrittenBullet]]:
    """
    Pipeline integration point: rewrites all bullets in a TailoredContent.
    Returns (new TailoredContent with rewritten texts, full RewrittenBullet list).
    TailoredContent.scored_bullets is NOT modified — original scores stay intact for UI diffs.
    """
    if level not in VALID_LEVELS:
        raise ValueError(f"level must be one of {VALID_LEVELS}, got {level!r}")

    # Build score lookup for relevance tier computation
    score_map: dict[str, float] = {
        sb.bullet.text: sb.combined_score for sb in tailored.scored_bullets
    }

    # Collect unique bullet texts + their relevance tiers in encounter order
    all_texts: list[str] = []
    all_tiers: list[str] = []
    seen: set[str] = set()
    for exp in tailored.experiences:
        for b in exp.bullets:
            if b.text not in seen:
                all_texts.append(b.text)
                all_tiers.append(_score_to_tier(score_map.get(b.text, 0.3)))
                seen.add(b.text)
    for proj in tailored.projects:
        for b in proj.bullets:
            if b.text not in seen:
                all_texts.append(b.text)
                all_tiers.append(_score_to_tier(score_map.get(b.text, 0.3)))
                seen.add(b.text)

    if not all_texts:
        return tailored, []

    rewritten_list = rewrite_section(all_texts, parsed_jd, level, relevance_tiers=all_tiers)

    # Stamp each RewrittenBullet with its tier (set by us, not the LLM)
    rewritten_list = [
        rb.model_copy(update={"relevance_tier": all_tiers[i]})
        for i, rb in enumerate(rewritten_list)
    ]

    def _apply(bullets: list[Bullet], rw_map: dict[str, RewrittenBullet]) -> list[Bullet]:
        out = []
        for b in bullets:
            rw = rw_map.get(b.text)
            out.append(b.model_copy(update={"text": rw.rewritten}) if rw else b)
        return out

    def _build_tailored(rw_map: dict[str, RewrittenBullet]) -> TailoredContent:
        return tailored.model_copy(update={
            "experiences": [
                exp.model_copy(update={"bullets": _apply(exp.bullets, rw_map)})
                for exp in tailored.experiences
            ],
            "projects": [
                proj.model_copy(update={"bullets": _apply(proj.bullets, rw_map)})
                for proj in tailored.projects
            ],
        })

    rw_map: dict[str, RewrittenBullet] = {r.original: r for r in rewritten_list}

    # ATS coverage check — if below 75%, inject missing keywords into top bullets
    skills_text = " ".join(
        list(tailored.skills.languages or [])
        + list(tailored.skills.ml_ai or [])
        + list(tailored.skills.tools or [])
    )
    report = ats_coverage(rewritten_list, parsed_jd, extra_text=skills_text)

    if report.coverage_pct < 0.75 and report.missing:
        missing_to_inject = report.missing[:5]
        top_bullets = sorted(
            [rb for rb in rewritten_list if rb.relevance_tier in ("high", "medium")],
            key=lambda rb: rb.confidence,
            reverse=True,
        )[:3]
        for rb in top_bullets:
            refreshed = rewrite_bullet(
                rb.original, parsed_jd, level,
                relevance_tier=rb.relevance_tier,
                inject_keywords=missing_to_inject,
            )
            refreshed = refreshed.model_copy(update={"relevance_tier": rb.relevance_tier})
            for idx, r in enumerate(rewritten_list):
                if r.original == rb.original:
                    rewritten_list[idx] = refreshed
                    break
        rw_map = {r.original: r for r in rewritten_list}
        logger.info(
            "Keyword injection pass: injected %s into %d bullets",
            missing_to_inject, len(top_bullets),
        )

    return _build_tailored(rw_map), rewritten_list


def ats_coverage(
    rewritten_bullets: list[RewrittenBullet],
    parsed_jd: ParsedJD,
    extra_text: str = "",
) -> ATSCoverageReport:
    """
    Compare parsed_jd.ats_keywords against the full rewritten text (+ extra_text).
    extra_text: append skills section, summary, etc. to widen coverage check.
    """
    full_text = (" ".join(r.rewritten for r in rewritten_bullets) + " " + extra_text).lower()

    covered: list[str] = []
    missing: list[str] = []
    for kw in parsed_jd.ats_keywords:
        (covered if kw.lower() in full_text else missing).append(kw)

    total = len(parsed_jd.ats_keywords)
    pct = len(covered) / total if total > 0 else 1.0

    suggestion = ""
    if pct < ATS_COVERAGE_THRESHOLD and missing:
        suggestion = (
            f"Coverage is {pct:.0%} ({len(covered)}/{total}). Consider adding these keywords to a "
            f"Technical Skills or Summary section: {', '.join(missing[:8])}"
        )

    return ATSCoverageReport(
        total_keywords=total,
        covered=len(covered),
        coverage_pct=pct,
        missing=missing,
        suggestion=suggestion,
    )


def analyze_fit_gaps(missing: list[str], master_resume: ResumeData) -> FitGapReport:
    """
    Classify missing ATS keywords by root cause.

    Searches every bullet, skill, project tag, and project name in the full master
    resume (not just the tailored slice). A keyword is a true_gap if it cannot be
    found there; buried if it exists but wasn't surfaced in this tailoring run.
    SKILL_ALIASES are checked so e.g. "kubernetes" matches a "docker" tag in corpus.
    """
    parts: list[str] = []
    for exp in master_resume.experiences:
        for b in exp.bullets:
            parts.append(b.text)
    for proj in master_resume.projects:
        parts.append(proj.name)
        parts.extend(proj.tags or [])
        for b in proj.bullets:
            parts.append(b.text)
    skills = master_resume.skills
    for category in (
        skills.languages, skills.ml_ai, skills.tools,
        skills.web, skills.rl_simulation, skills.robotics,
    ):
        if category:
            parts.extend(category)
    corpus = " ".join(parts).lower()

    true_gaps: list[str] = []
    buried: list[str] = []
    for kw in missing:
        kw_lower = kw.lower()
        found = kw_lower in corpus
        if not found and kw_lower in SKILL_ALIASES:
            found = any(tag in corpus for tag in SKILL_ALIASES[kw_lower])
        (buried if found else true_gaps).append(kw)

    return FitGapReport(true_gaps=true_gaps, buried=buried)


def generate_summary(parsed_jd: ParsedJD, tailored: TailoredContent) -> str:
    """
    Generate a 2-sentence professional summary tailored to the JD.
    Education is passed explicitly so the LLM cannot hallucinate school names.
    """
    top_bullets = sorted(
        tailored.scored_bullets, key=lambda sb: sb.combined_score, reverse=True
    )[:3]
    bullet_context = "\n".join(f"- {sb.bullet.text}" for sb in top_bullets)

    # Ground the LLM on real education — never let it invent this
    edu_lines = [
        f"{e.degree} — {e.school} ({e.dates})"
        for e in tailored.education
        if e.degree and e.school
    ]
    edu_str = "\n".join(edu_lines) if edu_lines else "Not provided"

    system = (
        "You are a professional resume writer. Write a concise professional summary for a resume "
        "targeting a specific role.\n\n"
        "HARD REQUIREMENTS:\n"
        "- Exactly 2 sentences, 35 words or fewer total.\n"
        "- Sentence 1: use the candidate's degree and school EXACTLY as written in 'Candidate education' "
        "below — do not rephrase, shorten, or substitute any part of it. "
        "Pair it with domain expertise and the strongest quantitative proof point from the bullets.\n"
        "- Sentence 2: name the specific technical work this candidate would do in this role "
        "(e.g. 'medical image classification', 'NLP model fine-tuning'). "
        "Do NOT describe the company's mission or goals.\n"
        "- NEVER invent school names, degrees, GPA, or any fact not present in the candidate data provided. "
        "If you are unsure of a detail, omit it — do not guess.\n"
        "- NEVER start with 'As a...', 'Detail-oriented', 'Results-driven', 'Passionate', or any adjective opener.\n"
        "- NEVER use the company's tagline, mission, or impact language — not verbatim and not paraphrased. "
        "This includes phrases like 'improve patient outcomes', 'AI-powered pathology', "
        "'revolutionizing', 'changing healthcare'. Use technical role language instead.\n"
        "- Sound specific and human — not a keyword list.\n\n"
        "Bad: 'As a detail-oriented ML engineer eager to contribute to AI-powered pathology at PathAI.' "
        "(generic opener, uses company tagline)\n"
        "Good format: '[Degree] candidate at [exact school name from data] with [domain] experience "
        "([metric from bullets]). Targeting [specific technical work] at [Company].'\n\n"
        "Return only the summary text. No JSON, no headers, no bullet points."
    )
    user = (
        f"Target role: {parsed_jd.job_title} at {parsed_jd.company}\n"
        f"Role focus: {parsed_jd.role_focus}\n"
        f"Key requirements: {'; '.join(parsed_jd.hard_requirements[:3])}\n\n"
        f"Candidate education (copy the school name EXACTLY — do not invent or substitute):\n{edu_str}\n\n"
        f"Candidate's strongest relevant work:\n{bullet_context}"
    )

    try:
        return generate(system, user, temperature=0.3, json_mode=False).strip()
    except Exception as exc:
        logger.warning("Summary generation failed: %s", exc)
        return ""
