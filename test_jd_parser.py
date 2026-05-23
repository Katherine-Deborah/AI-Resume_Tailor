"""Session 2 acceptance test: parse 3 different ML/DS job descriptions."""

import sys
from jd_parser import parse_jd, ParsedJD

JD_1 = """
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

JD_2 = """
Senior Data Scientist, Growth Analytics — Airbnb (Remote)

We are looking for a Senior Data Scientist to join our Growth Analytics team.
You will analyze user behavior, build causal inference models to evaluate the impact of
product experiments, and partner with engineers and PMs to drive growth decisions.

Requirements:
- 5+ years experience in data science or analytics
- Expert-level SQL and Python (pandas, numpy, scikit-learn)
- Strong background in statistics: A/B testing, causal inference, regression
- Experience with large-scale data (Hive, Spark, or BigQuery)
- Ability to communicate complex findings to non-technical stakeholders

Preferred:
- Experience with Bayesian methods or uplift modeling
- Familiarity with dbt or Airflow for data pipeline work
- Prior work in marketplace or two-sided platform analytics
"""

JD_3 = """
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
- Prior work in regulated industries (finance, healthcare, legal)

Preferred qualifications:
- Experience with LLM-based agents or RAG pipelines
- Knowledge of FINRA/SEC compliance requirements
- Experience with vector databases (Pinecone, Weaviate, pgvector)
"""


def check(jd: ParsedJD, label: str) -> bool:
    failures = []

    if not jd.job_title:
        failures.append("job_title is empty")
    if not jd.technical_skills:
        failures.append("technical_skills is empty")
    if not jd.ats_keywords:
        failures.append("ats_keywords is empty")
    if not jd.hard_requirements:
        failures.append("hard_requirements is empty")
    if not jd.role_focus:
        failures.append("role_focus is empty")
    if jd.seniority_level not in ("entry", "mid", "senior", "staff", "principal", "unknown"):
        failures.append(f"invalid seniority_level: {jd.seniority_level!r}")

    if failures:
        print(f"  FAIL [{label}]: {', '.join(failures)}")
        return False

    print(f"  PASS [{label}]")
    print(f"    title:      {jd.job_title}")
    print(f"    company:    {jd.company}")
    print(f"    seniority:  {jd.seniority_level}")
    print(f"    skills:     {jd.technical_skills[:5]}{'...' if len(jd.technical_skills) > 5 else ''}")
    print(f"    ats_kws:    {jd.ats_keywords[:5]}{'...' if len(jd.ats_keywords) > 5 else ''}")
    print(f"    focus:      {jd.role_focus}")
    return True


def main() -> None:
    tests = [
        ("ML Engineer / Waymo", JD_1),
        ("Senior Data Scientist / Airbnb", JD_2),
        ("Staff AI Engineer / JPMorgan", JD_3),
    ]

    passed = 0
    for label, jd_text in tests:
        print(f"\nParsing: {label}")
        try:
            result = parse_jd(jd_text)
            if check(result, label):
                passed += 1
        except Exception as exc:
            print(f"  ERROR [{label}]: {exc}")

    print(f"\n{'='*50}")
    print(f"Session 2 result: {passed}/{len(tests)} JDs parsed successfully")
    if passed < len(tests):
        sys.exit(1)


if __name__ == "__main__":
    main()
