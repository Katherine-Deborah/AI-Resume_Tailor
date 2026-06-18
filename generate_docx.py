"""Standalone script: re-run the PathAI JD through the full pipeline and export DOCX."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from config import settings
from jd_parser import parse_jd
from matcher import match_bullets, select_resume_content
from renderer import export_docx, render_to_pdf, export_plain_text
from resume_parser import load_resume
from rewriter import ats_coverage, generate_summary, rewrite_content

JD_TEXT = """Machine Learning Intern/Co-op (Fall 2026)

Who We Are
PathAI's mission is to improve patient outcomes with AI-powered pathology. Our platform promises substantial improvements to the accuracy of diagnosis and the efficacy of treatment of diseases like cancer, leveraging modern approaches in machine learning and artificial intelligence. We have a track record of success in deploying AI algorithms for histopathology in translational research, pathology labs and clinical trials.  Rigorous science and careful analysis is critical to the success of everything we do. Our team, composed of diverse employees with a wide range of backgrounds and experiences, is passionate about solving challenging problems and making a huge impact on patient outcomes.
Where You Fit
Our Intern/Co-op program is designed to give you a real-world view of what it's like to be a Machine Learning Engineer at PathAI. You will be embedded directly into our AI product and ML Core teams, working on active projects that have a direct impact on our technical roadmap and business goals.
You will collaborate with a cross-functional team of scientists, engineers, and product managers to translate clinical needs into scalable ML solutions. This is your chance to contribute to meaningful work that directly relates to patient outcomes.
Timeline:
This opportunity is for Fall 2026. We are looking for interns/co-ops who can commit to 3-6 months at PathAI (4-6 months preferred).
Location:
We have offices in Boston, MA and New York, NY and would prefer interns/co-ops who can work from one of those locations—however, we will also consider remote candidates (US based only).
What You'll Do
Contribute to the design, development, and evaluation of machine learning models for our AI products, AI services and core ML models.
Work on subprojects derived from our ongoing ML product roadmap, focusing on areas like model improvements with novel techniques.
Partner with our MLOps and platform teams to help build and improve our ML pipelines.
Participate in experimental design, analysis, and team knowledge-sharing initiatives like design reviews, technical forums and journal clubs.
What You Bring
Currently pursuing a M.S., or Ph.D. in Computer Science, Electrical Engineering, Biomedical Engineering with a focus on Computer Vision and Machine Learning.
Strong programming skills in Python and hands-on experience with ML frameworks (e.g., PyTorch, TensorFlow).
A solid grasp of the fundamentals of machine learning and/or computer vision.
Excellent communication skills and a desire to work in a highly collaborative, cross-functional environment.
A passion for our mission to improve patient outcomes.
[Nice-to-have] Any high impact contributions through any AI/ML publications, open-source projects and any AI based products.
We are looking for team players who are passionate about what they do and are willing to tackle any task to contribute to our goals. You could be exactly who we are looking for!
We Want To Hear From You
At PathAI, we are looking for individuals who are team players, are willing to do the work no matter how big or small it may be, and who are passionate about everything they do. If this sounds like you, even if you may not match the job description to a tee, we encourage you to apply. You could be exactly what we're looking for.
PathAI is an equal opportunity employer, dedicated to creating a workplace that is free of harassment and discrimination. We base our employment decisions on business needs, job requirements, and qualifications — that's all. We do not discriminate based on race, gender, religion, health, personal beliefs, age, family or parental status, or any other status. We don't tolerate any kind of discrimination or bias, and we are looking for teammates who feel the same way."""

LEVEL = "aggressive"
TEMPLATE = "resume_template.html"

def main():
    print("Step 1/6  Parsing JD...")
    parsed_jd = parse_jd(JD_TEXT)
    print(f"         > {parsed_jd.job_title} @ {parsed_jd.company}")

    print("Step 2/6  Loading & matching resume...")
    resume = load_resume(settings.master_resume_path)
    scored = match_bullets(parsed_jd, resume)
    tailored = select_resume_content(scored, parsed_jd, resume)

    print("Step 3/6  Generating summary...")
    try:
        summary = generate_summary(parsed_jd, tailored)
    except Exception as exc:
        print(f"         ! Summary failed ({exc}) - continuing without")
        summary = ""

    print(f"Step 4/6  Rewriting bullets ({LEVEL})...")
    tailored, rewritten = rewrite_content(tailored, parsed_jd, LEVEL)

    print("Step 5/6  ATS coverage check...")
    ats = ats_coverage(rewritten, parsed_jd, extra_text=summary)
    print(f"         >{ats.coverage_pct:.0%}  ({ats.covered}/{ats.total_keywords} keywords)")

    print("Step 6/6  Exporting files...")
    settings.output_dir.mkdir(parents=True, exist_ok=True)
    docx_path = settings.output_dir / "tailored_PathAI.docx"
    export_docx(tailored, str(docx_path), summary)
    print(f"         OKDOCX  → {docx_path}")

    # Also refresh PDF and TXT
    pdf_path = settings.output_dir / "tailored_PathAI.pdf"
    render_to_pdf(tailored, str(pdf_path), summary=summary, template_name=TEMPLATE)
    print(f"         OKPDF   → {pdf_path}")

    txt_path = settings.output_dir / "tailored_PathAI.txt"
    txt_path.write_text(export_plain_text(tailored, summary, TEMPLATE), encoding="utf-8")
    print(f"         OKTXT   → {txt_path}")

    print("\nDone.")

if __name__ == "__main__":
    main()
