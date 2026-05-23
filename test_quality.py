"""
Session 7 evaluation harness.
Run before and after prompt/code changes to compare rewrite quality.

Usage:
  python test_quality.py              # full eval, writes output/quality_eval.md
  python test_quality.py --pathai     # PathAI JD full pipeline only (faster)
"""

from __future__ import annotations
import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from config import settings
from resume_parser import load_resume, get_all_bullets
from jd_parser import parse_jd, ParsedJD
from matcher import match_bullets, select_resume_content
from rewriter import rewrite_bullet, rewrite_content, ats_coverage, generate_summary

logging.basicConfig(level=logging.WARNING)

# ── Job Descriptions ──────────────────────────────────────────────────────────

JD_PATHAI = """
Machine Learning Intern/Co-op (Fall 2026) — PathAI
Boston (Onsite), New York (Onsite) Preferred, or Remote

PathAI's mission is to improve patient outcomes with AI-powered pathology. Our platform promises
substantial improvements to the accuracy of diagnosis and the efficacy of treatment of diseases
like cancer, leveraging modern approaches in machine learning and artificial intelligence.

What You'll Do:
- Contribute to the design, development, and evaluation of machine learning models for our AI products.
- Work on subprojects derived from our ongoing ML product roadmap, focusing on model improvements.
- Partner with our MLOps and platform teams to help build and improve our ML pipelines.
- Participate in experimental design, analysis, and team knowledge-sharing.

What You Bring:
- Currently pursuing M.S. or Ph.D. in Computer Science, Electrical Engineering, or Biomedical
  Engineering with a focus on Computer Vision and Machine Learning.
- Strong programming skills in Python and hands-on experience with ML frameworks (PyTorch, TensorFlow).
- A solid grasp of machine learning and/or computer vision fundamentals.
- Nice-to-have: AI/ML publications, open-source projects, AI-based products.
"""

JD_WAYMO = """
Machine Learning Engineer — Waymo (Mountain View, CA)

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

JD_AIRBNB = """
Senior Data Scientist, Growth Analytics — Airbnb (Remote)

We are looking for a Senior Data Scientist to join our Growth Analytics team.
You will analyze user behavior, build causal inference models to evaluate the impact of
product experiments, and partner with engineers and PMs to drive growth decisions.

Requirements:
- 5+ years experience in data science or analytics
- Expert-level SQL and Python (pandas, numpy, scikit-learn)
- Strong background in statistics: A/B testing, causal inference, regression
- Experience with large-scale data (Hive, Spark, or BigQuery)

Preferred:
- Experience with Bayesian methods or uplift modeling
- Familiarity with dbt or Airflow for data pipeline work
- Prior work in marketplace or two-sided platform analytics
"""

JD_JPMORGAN = """
Staff AI/ML Engineer — JPMorgan Chase (New York, NY)

The AI & Machine Learning Center of Excellence is seeking a Staff Engineer to lead the
development of NLP-based solutions for risk and compliance use cases. You will architect
end-to-end ML systems, mentor junior engineers, and drive technical strategy for
document intelligence and entity extraction pipelines.

Basic qualifications:
- 8+ years of software/ML engineering experience
- Deep expertise in NLP: transformers, BERT, fine-tuning LLMs
- Python, PyTorch or HuggingFace Transformers
- Experience deploying ML models on AWS (SageMaker, Lambda, or ECS)

Preferred qualifications:
- Experience with LLM-based agents or RAG pipelines
- Knowledge of FINRA/SEC compliance requirements
- Experience with vector databases (Pinecone, Weaviate, pgvector)
"""

JD_MLOPS = """
MLOps Engineer — Stripe (Remote)

Build and maintain the infrastructure that powers Stripe's ML models at scale.
You will own the ML platform: training pipelines, model serving, experiment tracking,
and data validation. Work with teams across the company to deploy models safely to production.

Requirements:
- 2+ years of ML engineering or MLOps experience
- Strong Python skills; experience with MLflow, Airflow, or Kubeflow
- Experience with Docker and Kubernetes for containerized deployments
- Familiarity with CI/CD pipelines (GitHub Actions, Jenkins)
- Experience with model monitoring and data validation (Great Expectations, Evidently)

Preferred:
- Experience with distributed training (multi-GPU, DeepSpeed)
- Knowledge of model serving frameworks (Triton, BentoML, Ray Serve)
- Experience with a cloud provider (AWS SageMaker, GCP Vertex AI)
"""


# ── 5 representative bullets to test across all JDs ──────────────────────────
# Covering: high-relevance ML (ViT), MLOps (RecSys pipeline), medical CV (DR),
#           moderate-relevance (Keck LLM), and low-relevance (Gov India automation)

EVAL_BULLET_PREFIXES = [
    "Built a ViT in PyTorch from scratch",
    "Built full MLOps pipeline:",
    "Implemented a Two-Tower BPR model",
    "Designed LLM-based text-to-SQL chatbot",
    "Automated a manual inquiry workflow",
]


def find_bullets(resume):
    all_b = get_all_bullets(resume)
    found = []
    for prefix in EVAL_BULLET_PREFIXES:
        for b in all_b:
            if b.text.startswith(prefix):
                found.append(b)
                break
    return found


# ── Report helpers ────────────────────────────────────────────────────────────

def _truncate(text: str, max_len: int = 120) -> str:
    return text if len(text) <= max_len else text[:max_len] + "…"


def _md_row(*cells: str) -> str:
    return "| " + " | ".join(cells) + " |"


def _section(title: str) -> str:
    return f"\n## {title}\n"


# ── Full pipeline evaluation (PathAI) ────────────────────────────────────────

def run_full_pipeline_eval(jd_name: str, jd_text: str, resume) -> str:
    print(f"  [full pipeline] parsing JD…")
    parsed = parse_jd(jd_text)

    print(f"  [full pipeline] matching bullets…")
    scored = match_bullets(parsed, resume)
    tailored = select_resume_content(scored, parsed, resume)

    print(f"  [full pipeline] rewriting at moderate…")
    new_tailored, rewritten = rewrite_content(tailored, parsed, "moderate")

    print(f"  [full pipeline] generating summary…")
    summary = generate_summary(parsed, tailored)

    skills_text = " ".join(
        list(tailored.skills.languages or [])
        + list(tailored.skills.ml_ai or [])
        + list(tailored.skills.tools or [])
    )
    report = ats_coverage(rewritten, parsed, extra_text=summary + " " + skills_text)

    lines: list[str] = [f"\n## {jd_name} — FULL PIPELINE\n"]

    lines.append("### Parsed ATS Keywords\n")
    lines.append(", ".join(f"`{k}`" for k in parsed.ats_keywords) + "\n")

    lines.append("\n### Skills Selected\n")
    skill_fields = [
        ("Languages", tailored.skills.languages),
        ("ML/AI", tailored.skills.ml_ai),
        ("Tools", tailored.skills.tools),
        ("Web", tailored.skills.web),
        ("RL/Sim", tailored.skills.rl_simulation),
        ("Robotics", tailored.skills.robotics),
    ]
    for label, vals in skill_fields:
        if vals:
            lines.append(f"- **{label}:** {', '.join(vals)}\n")

    lines.append(f"\n### ATS Coverage: {report.coverage_pct:.0%} ({report.covered}/{report.total_keywords})\n")
    if report.missing:
        lines.append(f"Missing: {', '.join(f'`{k}`' for k in report.missing)}\n")

    lines.append("\n### Generated Summary\n")
    lines.append(f"> {summary}\n")

    lines.append("\n### Bullet Rewrites (moderate level)\n")
    lines.append(_md_row("Original (truncated)", "Rewritten (truncated)", "Keywords Added", "Tier", "Honest?"))
    lines.append(_md_row("---", "---", "---", "---", "---"))
    for rb in rewritten:
        kws = ", ".join(rb.keywords_added[:4]) if rb.keywords_added else "—"
        honest = "✗ FLAG" if rb.honesty_flag else "✓"
        lines.append(_md_row(
            _truncate(rb.original, 80),
            _truncate(rb.rewritten, 80),
            kws,
            rb.relevance_tier,
            honest,
        ))

    return "".join(lines)


# ── Rewrite-only evaluation (other JDs) ──────────────────────────────────────

def run_rewrite_only_eval(jd_name: str, jd_text: str, bullets) -> str:
    print(f"  [rewrite-only] parsing JD…")
    parsed = parse_jd(jd_text)

    print(f"  [rewrite-only] rewriting 5 bullets × 3 levels…")
    lines: list[str] = [f"\n## {jd_name} — REWRITE-ONLY\n"]
    lines.append(f"**ATS keywords:** {', '.join(f'`{k}`' for k in parsed.ats_keywords[:10])}\n\n")

    lines.append(_md_row("Original (truncated)", "Conservative", "Moderate", "Aggressive", "Honesty flags"))
    lines.append(_md_row("---", "---", "---", "---", "---"))

    for b in bullets:
        rewrites = {
            lvl: rewrite_bullet(b.text, parsed, lvl)
            for lvl in ("conservative", "moderate", "aggressive")
        }
        flags = [lvl for lvl, rb in rewrites.items() if rb.honesty_flag]
        flag_str = ", ".join(flags) if flags else "✓ all clean"
        lines.append(_md_row(
            _truncate(b.text, 70),
            _truncate(rewrites["conservative"].rewritten, 70),
            _truncate(rewrites["moderate"].rewritten, 70),
            _truncate(rewrites["aggressive"].rewritten, 70),
            flag_str,
        ))

    return "".join(lines)


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pathai", action="store_true", help="Run PathAI full pipeline only")
    args = parser.parse_args()

    print("Loading resume…")
    resume = load_resume(settings.master_resume_path)
    bullets = find_bullets(resume)
    print(f"Found {len(bullets)}/{len(EVAL_BULLET_PREFIXES)} eval bullets")
    if len(bullets) < len(EVAL_BULLET_PREFIXES):
        missing = [p for p in EVAL_BULLET_PREFIXES if not any(b.text.startswith(p) for b in bullets)]
        print(f"WARNING: could not find bullets starting with: {missing}")

    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    report_lines = [
        f"# Resume Quality Evaluation Report\n",
        f"Generated: {timestamp}\n\n",
        "Review each section for: keyword stuffing, tagline insertion, vagueness creep, "
        "over-inflation, metric loss, robotic tone.\n",
    ]

    print("\nRunning PathAI full pipeline…")
    report_lines.append(run_full_pipeline_eval("PathAI ML Intern", JD_PATHAI, resume))

    if not args.pathai:
        other_jds = [
            ("Waymo ML Engineer", JD_WAYMO),
            ("Airbnb Sr Data Scientist", JD_AIRBNB),
            ("JPMorgan Staff AI Engineer", JD_JPMORGAN),
            ("Stripe MLOps Engineer", JD_MLOPS),
        ]
        for name, jd_text in other_jds:
            print(f"\nRunning {name}…")
            report_lines.append(run_rewrite_only_eval(name, jd_text, bullets))

    output_path = settings.output_dir / "quality_eval.md"
    output_path.parent.mkdir(exist_ok=True)
    output_path.write_text("".join(report_lines), encoding="utf-8")
    print(f"\nReport written to: {output_path}")
    print("Open it and review each rewrite manually.")


if __name__ == "__main__":
    main()
