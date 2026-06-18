"""Session 5: Renderer — renders TailoredContent to HTML and exports ATS-friendly PDF."""

from __future__ import annotations
import io
import logging
from pathlib import Path

import pdfkit
import pypdf
from jinja2 import Environment, FileSystemLoader, select_autoescape

from matcher import TailoredContent
from config import settings

logger = logging.getLogger(__name__)

_PDF_OPTIONS = {
    "page-size": "Letter",
    "margin-top": "0.55in",
    "margin-bottom": "0.55in",
    "margin-left": "0.65in",
    "margin-right": "0.65in",
    "encoding": "UTF-8",
    "quiet": "",
}


# ── Internal helpers ──────────────────────────────────────────────────────────

def _get_pdfkit_config():
    """Locate wkhtmltopdf. Priority: settings override → Windows default path → PATH."""
    if settings.wkhtmltopdf_path:
        return pdfkit.configuration(wkhtmltopdf=settings.wkhtmltopdf_path)
    win_default = Path(r"C:\Program Files\wkhtmltopdf\bin\wkhtmltopdf.exe")
    if win_default.exists():
        return pdfkit.configuration(wkhtmltopdf=str(win_default))
    return None  # let pdfkit search PATH


def _page_count(pdf_bytes: bytes) -> int:
    reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
    return len(reader.pages)


def _trim_one_bullet(tailored: TailoredContent) -> tuple[TailoredContent, str | None]:
    """
    Remove the last bullet from the last project that still has >1 bullet.
    Falls back to experiences. Bullets are in score-descending order from the matcher,
    so the last bullet in each section is the lowest-priority one.
    Returns (trimmed_tailored, removed_text) or (tailored, None) if nothing can be trimmed.
    """
    # Try projects last-to-first
    for i in range(len(tailored.projects) - 1, -1, -1):
        proj = tailored.projects[i]
        if len(proj.bullets) > 1:
            removed_text = proj.bullets[-1].text
            new_projects = list(tailored.projects)
            new_projects[i] = proj.model_copy(update={"bullets": proj.bullets[:-1]})
            return tailored.model_copy(update={"projects": new_projects}), removed_text

    # Fall back to experiences last-to-first
    for i in range(len(tailored.experiences) - 1, -1, -1):
        exp = tailored.experiences[i]
        if len(exp.bullets) > 1:
            removed_text = exp.bullets[-1].text
            new_exps = list(tailored.experiences)
            new_exps[i] = exp.model_copy(update={"bullets": exp.bullets[:-1]})
            return tailored.model_copy(update={"experiences": new_exps}), removed_text

    return tailored, None


def _jinja_env() -> Environment:
    return Environment(
        loader=FileSystemLoader(str(settings.template_dir)),
        autoescape=select_autoescape(["html"]),
    )


# ── Public API ────────────────────────────────────────────────────────────────

def render_resume(
    tailored: TailoredContent,
    summary: str = "",
    template_name: str = "resume_template.html",
) -> str:
    """Render TailoredContent to an HTML string using a Jinja2 template."""
    env = _jinja_env()
    template = env.get_template(template_name)
    return template.render(
        header=tailored.header,
        summary=summary,
        experiences=tailored.experiences,
        projects=tailored.projects,
        education=tailored.education,
        skills=tailored.skills,
        certifications=tailored.certifications,
    )


def export_pdf(html: str, output_path: str) -> str:
    """Convert an HTML string to PDF via pdfkit + wkhtmltopdf. Returns output_path."""
    config = _get_pdfkit_config()
    kwargs = {"options": _PDF_OPTIONS}
    if config is not None:
        kwargs["configuration"] = config
    pdfkit.from_string(html, output_path, **kwargs)
    return output_path


def export_docx(
    tailored: TailoredContent,
    output_path: str,
    summary: str = "",
) -> str:
    """Export TailoredContent to an editable Word document (.docx). Returns output_path."""
    from docx import Document
    from docx.shared import Pt
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    doc = Document()

    # Remove default empty paragraph Word adds
    for para in doc.paragraphs:
        p = para._element
        p.getparent().remove(p)

    def _heading(text: str, level: int):
        h = doc.add_heading(text, level=level)
        h.alignment = WD_ALIGN_PARAGRAPH.LEFT
        return h

    def _add_section(title: str):
        _heading(title, level=2)

    def _add_bullets(bullets):
        for b in bullets:
            doc.add_paragraph(b.text, style="List Bullet")

    # ── Name ──────────────────────────────────────────────────────────────────
    _heading(tailored.header.name, level=1)

    # ── Contact line ──────────────────────────────────────────────────────────
    contact_parts = [tailored.header.email]
    if tailored.header.linkedin:
        contact_parts.append(tailored.header.linkedin)
    if tailored.header.github:
        contact_parts.append(tailored.header.github)
    if tailored.header.portfolio:
        contact_parts.append(tailored.header.portfolio)
    p = doc.add_paragraph(" | ".join(contact_parts))
    p.runs[0].font.size = Pt(10)

    # ── Summary ───────────────────────────────────────────────────────────────
    if summary:
        _add_section("Summary")
        doc.add_paragraph(summary)

    # ── Professional Experience ───────────────────────────────────────────────
    if tailored.experiences:
        _add_section("Professional Experience")
        for exp in tailored.experiences:
            p = doc.add_paragraph()
            run = p.add_run(exp.company)
            run.bold = True
            if exp.location:
                p.add_run(f" — {exp.location}")
            if exp.dates:
                p.add_run(f"  |  {exp.dates}")
            doc.add_paragraph(exp.role).runs[0].italic = True
            _add_bullets(exp.bullets)

    # ── Projects ─────────────────────────────────────────────────────────────
    if tailored.projects:
        _add_section("Projects")
        for proj in tailored.projects:
            p = doc.add_paragraph()
            run = p.add_run(proj.name)
            run.bold = True
            if proj.github:
                p.add_run(f"  (Open Source)  {proj.github}")
            _add_bullets(proj.bullets)

    # ── Education ─────────────────────────────────────────────────────────────
    if tailored.education:
        _add_section("Education")
        for edu in tailored.education:
            p = doc.add_paragraph()
            run = p.add_run(edu.school)
            run.bold = True
            if edu.location:
                p.add_run(f" — {edu.location}")
            if edu.dates:
                p.add_run(f"  |  {edu.dates}")
            doc.add_paragraph(edu.degree)
            if edu.coursework:
                doc.add_paragraph("Relevant coursework: " + ", ".join(edu.coursework))

    # ── Technical Skills ──────────────────────────────────────────────────────
    skill_rows: list[tuple[str, str]] = []
    s = tailored.skills
    if s.languages:
        skill_rows.append(("Languages", ", ".join(s.languages)))
    if s.ml_ai:
        skill_rows.append(("ML / AI", ", ".join(s.ml_ai)))
    if s.tools:
        skill_rows.append(("Tools & Infra", ", ".join(s.tools)))
    if s.web:
        skill_rows.append(("Web", ", ".join(s.web)))
    if s.rl_simulation:
        skill_rows.append(("RL & Simulation", ", ".join(s.rl_simulation)))
    if s.robotics:
        skill_rows.append(("Robotics", ", ".join(s.robotics)))

    if skill_rows:
        _add_section("Technical Skills")
        for label, value in skill_rows:
            p = doc.add_paragraph()
            run = p.add_run(f"{label}: ")
            run.bold = True
            p.add_run(value)

    # ── Certifications ────────────────────────────────────────────────────────
    if tailored.certifications:
        _add_section("Certifications")
        for cert in tailored.certifications:
            p = doc.add_paragraph()
            run = p.add_run(cert.name)
            run.bold = True
            if cert.issuer:
                p.add_run(f" — {cert.issuer}")

    doc.save(output_path)
    return output_path


def export_plain_text(
    tailored: TailoredContent,
    summary: str = "",
    template_name: str = "resume_template.html",
) -> str:
    """Render resume to clean plain text by stripping HTML tags."""
    from bs4 import BeautifulSoup
    html = render_resume(tailored, summary, template_name)
    soup = BeautifulSoup(html, "html.parser")
    body = soup.body or soup
    lines = [line.strip() for line in body.get_text(separator="\n").splitlines()]
    return "\n".join(l for l in lines if l)


def render_to_pdf(
    tailored: TailoredContent,
    output_path: str,
    summary: str = "",
    template_name: str = "resume_template.html",
    max_trim: int = 10,
) -> tuple[str, list[str]]:
    """
    Render TailoredContent to a one-page PDF with automatic bullet trimming.

    Iteratively removes the lowest-priority bullet (last bullet of last section,
    since matcher sorts bullets score-descending) until the PDF fits on one page
    or max_trim is reached.

    Returns:
        (pdf_path, trimmed_bullet_texts)
    """
    settings.output_dir.mkdir(parents=True, exist_ok=True)

    config = _get_pdfkit_config()
    kwargs = {"options": _PDF_OPTIONS}
    if config is not None:
        kwargs["configuration"] = config

    trimmed: list[str] = []
    current = tailored

    for attempt in range(max_trim + 1):
        html = render_resume(current, summary, template_name)

        # Render to bytes (no file write yet) so we can check page count cheaply
        pdf_bytes: bytes = pdfkit.from_string(html, False, **kwargs)
        pages = _page_count(pdf_bytes)

        if pages <= 1:
            Path(output_path).write_bytes(pdf_bytes)
            if trimmed:
                logger.info("One-page enforcement removed %d bullet(s): %s", len(trimmed), trimmed)
            return output_path, trimmed

        if attempt == max_trim:
            logger.warning("Reached max_trim=%d; PDF is still %d page(s). Saving anyway.", max_trim, pages)
            Path(output_path).write_bytes(pdf_bytes)
            return output_path, trimmed

        current, removed = _trim_one_bullet(current)
        if removed is None:
            logger.warning("Cannot trim further; saving %d-page PDF.", pages)
            Path(output_path).write_bytes(pdf_bytes)
            return output_path, trimmed

        logger.info("Trimmed bullet (attempt %d/%d): %s", attempt + 1, max_trim, removed[:80])
        trimmed.append(removed)

    # Unreachable, but satisfies type checker
    return output_path, trimmed
