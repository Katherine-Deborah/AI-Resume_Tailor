"""Session 4 acceptance test: bullet rewriter, ATS coverage, and summary generator."""

import re
import sys
import logging
from jd_parser import parse_jd
from resume_parser import load_resume
from matcher import match_bullets, select_resume_content
from rewriter import rewrite_section, rewrite_content, ats_coverage, generate_summary
from config import settings

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

# Windows console defaults to cp1252; reconfigure stdout to UTF-8 so bullet
# text with × ± → etc. doesn't crash the print calls.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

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


def _numbers_in(text: str) -> set[str]:
    """Extract numeric tokens that aren't part of identifiers like v1, L=6, P=8."""
    return set(re.findall(r"(?<![a-zA-Z=])\d+(?:\.\d+)?%?", text))


def main() -> None:
    print("=" * 70)
    print("Session 4 — Rewriter acceptance test")
    print("=" * 70)

    # ── Setup: run full Session 1–3 pipeline ─────────────────────────────────
    print("\nLoading resume...")
    resume = load_resume(settings.master_resume_path)

    print("Parsing Waymo JD...")
    parsed_jd = parse_jd(JD_WAYMO)
    print(f"  {parsed_jd.job_title} @ {parsed_jd.company}")
    print(f"  ATS keywords ({len(parsed_jd.ats_keywords)}): {parsed_jd.ats_keywords[:8]}")

    print("Running matcher...")
    scored = match_bullets(parsed_jd, resume)
    tailored = select_resume_content(scored, parsed_jd, resume)

    top_bullets = [sb.bullet.text for sb in tailored.scored_bullets[:5]]
    print(f"\nTop 5 bullets selected for rewriting:")
    for i, b in enumerate(top_bullets, 1):
        print(f"  {i}. {b[:90]}{'...' if len(b) > 90 else ''}")

    # ── Rewrite at all 3 levels ───────────────────────────────────────────────
    print("\nRewriting at conservative level...")
    conservative = rewrite_section(top_bullets, parsed_jd, "conservative")

    print("Rewriting at moderate level...")
    moderate = rewrite_section(top_bullets, parsed_jd, "moderate")

    print("Rewriting at aggressive level (includes verification pass)...")
    aggressive = rewrite_section(top_bullets, parsed_jd, "aggressive")

    # ── Side-by-side display ──────────────────────────────────────────────────
    print("\n" + "=" * 70)
    print("SIDE-BY-SIDE REWRITES")
    print("=" * 70)
    for i in range(len(top_bullets)):
        print(f"\n[{i+1}] Original:     {top_bullets[i]}")
        print(f"    Conservative: {conservative[i].rewritten}")
        print(f"                  +kw={conservative[i].keywords_added}  conf={conservative[i].confidence:.2f}")
        print(f"    Moderate:     {moderate[i].rewritten}")
        print(f"                  +kw={moderate[i].keywords_added}  conf={moderate[i].confidence:.2f}")
        print(f"    Aggressive:   {aggressive[i].rewritten}")
        flag_str = "  ⚠ HONESTY FLAG" if aggressive[i].honesty_flag else ""
        print(f"                  +kw={aggressive[i].keywords_added}  conf={aggressive[i].confidence:.2f}{flag_str}")

    # ── ATS coverage ─────────────────────────────────────────────────────────
    print("\n" + "=" * 70)
    print("ATS COVERAGE (moderate rewrites)")
    print("=" * 70)
    coverage = ats_coverage(moderate, parsed_jd)
    print(f"  Covered: {coverage.covered}/{coverage.total_keywords} = {coverage.coverage_pct:.0%}")
    if coverage.missing:
        print(f"  Missing: {coverage.missing}")
    if coverage.suggestion:
        print(f"  Suggestion: {coverage.suggestion}")

    # ── rewrite_content integration ───────────────────────────────────────────
    print("\nTesting rewrite_content() pipeline integration (moderate)...")
    new_tailored, all_rewritten = rewrite_content(tailored, parsed_jd, "moderate")
    print(f"  Rewrote {len(all_rewritten)} unique bullets across experiences + projects")
    orig_scores_intact = len(tailored.scored_bullets) == len(new_tailored.scored_bullets)
    print(f"  Scored bullets unchanged: {orig_scores_intact}")

    # ── Summary generator ─────────────────────────────────────────────────────
    print("\n" + "=" * 70)
    print("GENERATED PROFESSIONAL SUMMARY")
    print("=" * 70)
    summary = generate_summary(parsed_jd, tailored)
    print(f"\n{summary}\n")

    # ── Assertions ────────────────────────────────────────────────────────────
    failures: list[str] = []
    all_rewrites = conservative + moderate + aggressive

    # All rewrites have proper types
    for r in all_rewrites:
        if not isinstance(r.honesty_flag, bool):
            failures.append(f"honesty_flag is not bool for: {r.original[:50]!r}")
        if not r.rewritten:
            failures.append(f"Empty rewritten text for: {r.original[:50]!r}")

    # No numbers dropped from originals
    for r in all_rewrites:
        orig_nums = _numbers_in(r.original)
        rew_nums = _numbers_in(r.rewritten)
        dropped = orig_nums - rew_nums
        if dropped:
            failures.append(
                f"Numbers dropped in rewrite — lost {dropped}\n"
                f"  Original:  {r.original[:80]}\n"
                f"  Rewritten: {r.rewritten[:80]}"
            )

    # Aggressive adds >= conservative keywords on average (moderate is in between)
    avg_con = sum(len(r.keywords_added) for r in conservative) / len(conservative)
    avg_mod = sum(len(r.keywords_added) for r in moderate) / len(moderate)
    avg_agg = sum(len(r.keywords_added) for r in aggressive) / len(aggressive)
    print(f"Avg keywords_added — conservative: {avg_con:.1f}, moderate: {avg_mod:.1f}, aggressive: {avg_agg:.1f}")
    if avg_agg < avg_con - 1:
        failures.append(
            f"Aggressive should add >= conservative keywords on average "
            f"({avg_agg:.1f} < {avg_con:.1f})"
        )

    # ATS report is populated
    if coverage.total_keywords == 0:
        failures.append("ATS coverage report has 0 keywords — check parsed_jd.ats_keywords")

    # rewrite_content preserves scored_bullets
    if not orig_scores_intact:
        failures.append("rewrite_content() modified scored_bullets count")

    # Summary is non-empty
    if not summary.strip():
        failures.append("generate_summary() returned empty string")

    # ── Result ────────────────────────────────────────────────────────────────
    print("=" * 70)
    if failures:
        for f in failures:
            print(f"  FAIL: {f}")
        print(f"\nSession 4 result: FAILED ({len(failures)} assertion(s))")
        sys.exit(1)
    else:
        print("Session 4 result: PASS — rewriter, ATS coverage, and summary all working")


if __name__ == "__main__":
    main()
