"""Session 5 acceptance test: HTML renderer + PDF export + one-page enforcement."""

import sys
import logging
from pathlib import Path

import pypdf

from jd_parser import parse_jd
from resume_parser import load_resume
from matcher import match_bullets, select_resume_content
from rewriter import rewrite_content, ats_coverage, generate_summary
from renderer import render_resume, render_to_pdf
from config import settings

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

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

OUTPUT_PATH = str(settings.output_dir / "waymo_renderer_test.pdf")
HTML_PATH = str(settings.output_dir / "waymo_renderer_test.html")


def main() -> None:
    print("=" * 70)
    print("Session 5 — Renderer acceptance test")
    print("=" * 70)

    # ── Step 1: Load resume ───────────────────────────────────────────────────
    print("\n[1/6] Loading resume...")
    resume = load_resume(settings.master_resume_path)
    print(f"  {len(resume.experiences)} experiences, {len(resume.projects)} projects")

    # ── Step 2: Parse JD ─────────────────────────────────────────────────────
    print("\n[2/6] Parsing Waymo JD...")
    parsed_jd = parse_jd(JD_WAYMO)
    print(f"  {parsed_jd.job_title} @ {parsed_jd.company}")
    print(f"  ATS keywords ({len(parsed_jd.ats_keywords)}): {parsed_jd.ats_keywords[:8]}")

    # ── Step 3: Match + select ────────────────────────────────────────────────
    print("\n[3/6] Scoring and selecting resume content...")
    scored = match_bullets(parsed_jd, resume)
    tailored = select_resume_content(scored, parsed_jd, resume)
    total_bullets = sum(len(e.bullets) for e in tailored.experiences) + \
                    sum(len(p.bullets) for p in tailored.projects)
    print(f"  {len(tailored.projects)} projects selected, {total_bullets} bullets total")

    # ── Step 4: Rewrite (moderate) ────────────────────────────────────────────
    print("\n[4/6] Rewriting bullets (moderate)...")
    tailored, rewritten = rewrite_content(tailored, parsed_jd, "moderate")
    honesty_flags = [r for r in rewritten if r.honesty_flag]
    print(f"  {len(rewritten)} bullets rewritten, {len(honesty_flags)} honesty flag(s)")

    # ── Step 5: Generate summary ──────────────────────────────────────────────
    print("\n[5/6] Generating professional summary...")
    summary = generate_summary(parsed_jd, tailored)
    print(f"  Summary ({len(summary)} chars): {summary[:120]}...")

    # ── Step 6: Render HTML + export PDF ─────────────────────────────────────
    print("\n[6/6] Rendering HTML and exporting PDF...")
    settings.output_dir.mkdir(parents=True, exist_ok=True)

    html = render_resume(tailored, summary=summary)

    # Save HTML for inspection
    Path(HTML_PATH).write_text(html, encoding="utf-8")
    print(f"  HTML saved: {HTML_PATH}")

    pdf_path, trimmed = render_to_pdf(tailored, OUTPUT_PATH, summary=summary, max_trim=20)
    print(f"  PDF saved:  {pdf_path}")

    if trimmed:
        print(f"  One-page enforcement trimmed {len(trimmed)} bullet(s):")
        for t in trimmed:
            print(f"    - {t[:90]}")

    # ── Assertions ────────────────────────────────────────────────────────────
    print("\n── Assertions ──")
    failures: list[str] = []

    # HTML sanity
    assert resume.header.name in html, "FAIL: name not found in HTML"
    print(f"  PASS  name '{resume.header.name}' present in HTML")

    for section in ["Professional Experience", "Projects", "Education", "Technical Skills"]:
        assert section.upper() in html.upper(), f"FAIL: section '{section}' missing from HTML"
        print(f"  PASS  section '{section}' present")

    # PDF exists and is non-empty
    pdf_file = Path(pdf_path)
    assert pdf_file.exists(), "FAIL: PDF file not created"
    assert pdf_file.stat().st_size > 1024, "FAIL: PDF file suspiciously small"
    print(f"  PASS  PDF exists ({pdf_file.stat().st_size // 1024} KB)")

    # Page count
    import io
    reader = pypdf.PdfReader(io.BytesIO(pdf_file.read_bytes()))
    pages = len(reader.pages)
    assert pages == 1, f"FAIL: PDF is {pages} page(s), expected 1"
    print(f"  PASS  PDF is exactly 1 page")

    # ATS coverage report
    coverage = ats_coverage(rewritten, parsed_jd, extra_text=" ".join(settings.output_dir.name))
    print(f"\n── ATS Coverage ──")
    print(f"  {coverage.covered}/{coverage.total_keywords} keywords covered "
          f"({coverage.coverage_pct:.0%})")
    if coverage.missing:
        print(f"  Missing: {', '.join(coverage.missing[:10])}")
    if coverage.suggestion:
        print(f"  Suggestion: {coverage.suggestion}")

    if failures:
        print(f"\n{len(failures)} FAILURE(S):")
        for f in failures:
            print(f"  {f}")
        sys.exit(1)
    else:
        print("\nAll assertions PASS — Session 5 complete.")
        print(f"\nOpen the PDF to verify visually: {pdf_path}")
        print(f"Open the HTML to inspect template: {HTML_PATH}")


if __name__ == "__main__":
    main()
