"""Session 3 acceptance test: two-pass matcher and content selector."""

import sys
import logging
from jd_parser import parse_jd
from resume_parser import load_resume
from matcher import match_bullets, select_resume_content
from config import settings

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

JD_WAYMO = """
Machine Learning Engineer — Waymo (Mountain View, CA)

About the role:
Join Waymo's ML Platform team to build and scale the infrastructure powering self-driving AI.
You will design and deploy large-scale training pipelines, optimize model serving latency,
and collaborate with research teams to bring cutting-edge models to production.

Minimum qualifications:
- BS/MS/PhD in Computer Science, ML, or related field
- 3+ years of experience in machine learning engineering
- Proficiency in Python; experience with TensorFlow or JAX
- Experience with distributed training (multi-GPU or TPU)
- Familiarity with Docker, Kubernetes, and CI/CD pipelines

Preferred qualifications:
- Experience with model quantization and inference optimization
- Knowledge of MLflow or Kubeflow
- Experience with large-scale data processing (Apache Beam, Spark)
- Prior work on perception, prediction, or planning models for autonomous systems
"""


def main() -> None:
    print("Loading resume...")
    resume = load_resume(settings.master_resume_path)
    total_bullets = sum(len(e.bullets) for e in resume.experiences) + sum(len(p.bullets) for p in resume.projects)
    print(f"  {total_bullets} bullets, {len(resume.projects)} projects, {len(resume.experiences)} experiences")

    print("\nParsing Waymo JD...")
    parsed_jd = parse_jd(JD_WAYMO)
    print(f"  {parsed_jd.job_title} @ {parsed_jd.company}  [{parsed_jd.seniority_level}]")
    print(f"  ATS keywords: {parsed_jd.ats_keywords[:8]}")

    print("\nRunning two-pass matcher...")
    scored = match_bullets(parsed_jd, resume)

    print("\nTop 10 bullets by combined score:")
    for i, sb in enumerate(scored[:10], 1):
        label = f"[{sb.combined_score:.3f}] tag={sb.tag_score:.2f} llm={sb.llm_score}"
        print(f"  {i:2d}. {label}  [{sb.bullet.source}]")
        print(f"       {sb.bullet.text[:95]}{'...' if len(sb.bullet.text) > 95 else ''}")
        if sb.reasoning:
            print(f"       -> {sb.reasoning[:80]}")

    print("\nBottom 5 bullets (should be least relevant):")
    for sb in scored[-5:]:
        print(f"  [{sb.combined_score:.3f}]  [{sb.bullet.source}]  {sb.bullet.text[:70]}...")

    print("\nSelecting resume content (max 3 bullets/section, top 5 projects)...")
    tailored = select_resume_content(scored, parsed_jd, resume)

    print(f"\nSelected {len(tailored.projects)} projects (ranked by relevance):")
    for proj in tailored.projects:
        scores = [
            next((sb.combined_score for sb in scored if sb.bullet.text == b.text), 0.0)
            for b in proj.bullets
        ]
        avg = sum(scores) / max(len(scores), 1)
        print(f"  [{avg:.3f}] {proj.name}  ({len(proj.bullets)} bullets)")

    print(f"\nAll {len(tailored.experiences)} experiences:")
    for exp in tailored.experiences:
        print(f"  {exp.company} — {exp.role}: {len(exp.bullets)} bullets selected")

    print("\nSkills retained vs. full resume:")
    full = resume.skills
    kept = tailored.skills
    for cat, full_list, kept_list in [
        ("languages", full.languages, kept.languages),
        ("ml_ai",     full.ml_ai,     kept.ml_ai),
        ("tools",     full.tools,     kept.tools),
        ("web",       full.web,       kept.web),
        ("rl_sim",    full.rl_simulation, kept.rl_simulation),
    ]:
        if full_list:
            print(f"  {cat}: {len(kept_list)}/{len(full_list)} — {kept_list}")

    # ── Assertions ─────────────────────────────────────────────────────────────
    failures: list[str] = []

    if len(tailored.experiences) != len(resume.experiences):
        failures.append(
            f"All experiences should be included: expected {len(resume.experiences)}, "
            f"got {len(tailored.experiences)}"
        )

    if len(tailored.projects) > 5:
        failures.append(f"Too many projects selected: {len(tailored.projects)} > 5")

    ml_tags = {"ml", "cv", "rl", "nlp", "pytorch", "tensorflow"}
    top_proj_tags = {t for p in tailored.projects for t in p.tags}
    if not top_proj_tags & ml_tags:
        failures.append("No ML/CV/RL project found in top 5 selected projects")

    full_flat = set(
        full.languages + full.ml_ai + full.tools + full.web
        + full.rl_simulation + full.robotics
    )
    kept_flat = set(
        kept.languages + kept.ml_ai + kept.tools + kept.web
        + kept.rl_simulation + kept.robotics
    )
    if not kept_flat.issubset(full_flat):
        extras = kept_flat - full_flat
        failures.append(f"Kept skills contain unknown items: {extras}")

    # Soft check: gamedev bullets should be outscored by ML bullets
    gamedev_bullets = [sb for sb in scored if "gamedev" in sb.bullet.tags]
    if gamedev_bullets:
        avg_gamedev = sum(sb.combined_score for sb in gamedev_bullets) / len(gamedev_bullets)
        avg_top5 = sum(sb.combined_score for sb in scored[:5]) / 5
        print(f"\nGamedev avg score: {avg_gamedev:.3f}  |  Top-5 avg score: {avg_top5:.3f}")
        if avg_gamedev >= avg_top5:
            print("  WARNING: gamedev scoring >= top-5 — check alias dict or LLM scoring")

    print(f"\n{'=' * 55}")
    if failures:
        for f in failures:
            print(f"  FAIL: {f}")
        print(f"Session 3 result: FAILED ({len(failures)} assertion(s))")
        sys.exit(1)
    else:
        print("Session 3 result: PASS — matcher and selector working correctly")


if __name__ == "__main__":
    main()
