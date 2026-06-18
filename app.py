"""Session 6–8: Gradio UI — full pipeline with template choice, plain-text export,
history save/load, and JD URL scraping."""

from __future__ import annotations
import html as _html
import logging
import re

import gradio as gr

from config import settings
from history_manager import list_runs, load_run, save_run
from jd_parser import parse_jd
from jd_scraper import ScrapingError, scrape_jd
from matcher import match_bullets, select_resume_content
from renderer import export_docx, export_pdf, export_plain_text, render_resume, render_to_pdf
from resume_parser import load_resume
from rewriter import analyze_fit_gaps, ats_coverage, generate_summary, rewrite_content

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

_LEVELS = ["conservative", "moderate", "aggressive"]
_SAFE = re.compile(r"[^a-zA-Z0-9_-]")
_TEMPLATE_MAP = {
    "clean-modern": "resume_template.html",
    "traditional": "resume_template_traditional.html",
}


def _srcdoc_iframe(html_content: str) -> str:
    """Same-origin srcdoc iframe so parent JS can make it contenteditable."""
    escaped = _html.escape(html_content)
    return (
        f'<iframe srcdoc="{escaped}" class="resume-preview-frame" '
        'style="width:100%;height:840px;border:1px solid #ddd;border-radius:4px;">'
        '</iframe>'
    )


_JS_SETUP = """
function() {
  function setupEditorOnIframe(iframe) {
    if (iframe._editorReady) return;
    iframe._editorReady = true;

    function syncToStore(doc) {
      var ta = document.querySelector('#resume-html-store textarea');
      if (!ta || !doc || !doc.body) return;
      doc.body.removeAttribute('contenteditable');
      var fullHtml = '<!DOCTYPE html>\\n' + doc.documentElement.outerHTML;
      doc.body.contentEditable = 'true';
      var nativeSetter = Object.getOwnPropertyDescriptor(
        window.HTMLTextAreaElement.prototype, 'value'
      ).set;
      nativeSetter.call(ta, fullHtml);
      ta.dispatchEvent(new Event('input', {bubbles: true}));
    }

    function attachEditing() {
      try {
        var doc = iframe.contentDocument;
        if (!doc || !doc.body) { iframe._editorReady = false; return; }
        doc.body.contentEditable = 'true';
        doc.body.style.outline = 'none';
        doc.body.style.cursor = 'text';
        doc.body.addEventListener('input', function() { syncToStore(doc); });
      } catch(e) {
        console.warn('Resume editor setup error:', e);
        iframe._editorReady = false;
      }
    }

    if (iframe.contentDocument && iframe.contentDocument.readyState === 'complete') {
      attachEditing();
    } else {
      iframe.addEventListener('load', attachEditing);
    }
  }

  var observer = new MutationObserver(function(mutations) {
    mutations.forEach(function(m) {
      m.addedNodes.forEach(function(node) {
        if (node.nodeType !== 1) return;
        if (node.matches && node.matches('.resume-preview-frame')) {
          setupEditorOnIframe(node);
        }
        var frames = node.querySelectorAll ? node.querySelectorAll('.resume-preview-frame') : [];
        Array.prototype.forEach.call(frames, setupEditorOnIframe);
      });
    });
  });

  observer.observe(document.body, {childList: true, subtree: true});
  Array.prototype.forEach.call(
    document.querySelectorAll('.resume-preview-frame'), setupEditorOnIframe
  );
}
"""


def _run_choices() -> list[tuple[str, str]]:
    """Build dropdown choices from history, most recent first."""
    choices = []
    for r in list_runs():
        ts = r["timestamp"][:16].replace("T", " ")
        pct = f"{r['ats_coverage_pct']:.0%}"
        label = f"{ts} — {r['company']} | {r['job_title']} | {r['level']} | {pct} ATS"
        choices.append((label, r["run_id"]))
    return choices


def render_edited_pdf(raw_html: str) -> str | None:
    """Generate a PDF from the user-edited resume HTML, no automatic bullet trimming."""
    if not raw_html or not raw_html.strip():
        return None
    try:
        clean = re.sub(r'\s*contenteditable="[^"]*"', "", raw_html)
        out_path = settings.output_dir / "tailored_edited.pdf"
        export_pdf(clean, str(out_path))
        return str(out_path)
    except Exception as exc:
        logger.error("Edited PDF render failed: %s", exc)
        return None


def _reset_preview(original_html: str) -> tuple:
    """Restore the editable preview and html_store to the original AI-generated HTML."""
    if not original_html:
        return gr.update(), gr.update()
    return _srcdoc_iframe(original_html), original_html


def _status_only(msg: str) -> tuple:
    """Yield when only the status line should change; all other outputs are blank."""
    return (msg, "", None, None, None, "", [], "", gr.update(value="", visible=False), "", [], gr.update(), "", gr.update())


def run_pipeline(jd_text: str, level: str, template_label: str):
    """Generator — yields 10-tuple at each pipeline stage so the status box streams."""
    template_name = _TEMPLATE_MAP.get(template_label, "resume_template.html")

    # ── Validation ────────────────────────────────────────────────────────────
    if not jd_text or not jd_text.strip():
        yield _status_only("⚠ Please paste a job description.")
        return

    word_count = len(jd_text.split())
    if word_count < 50:
        yield _status_only(f"⚠ JD too short ({word_count} words). Please paste the full posting.")
        return

    # ── Stage 1: Parse JD ─────────────────────────────────────────────────────
    yield _status_only("Parsing job description...")
    try:
        parsed_jd = parse_jd(jd_text)
    except Exception as exc:
        yield _status_only(f"❌ JD parsing failed: {exc}")
        return

    # ── Stage 2: Load & match resume ─────────────────────────────────────────
    yield _status_only(f"Parsed: {parsed_jd.job_title} @ {parsed_jd.company}. Matching resume...")
    try:
        resume = load_resume(settings.master_resume_path)
        scored = match_bullets(parsed_jd, resume)
        tailored = select_resume_content(scored, parsed_jd, resume)
    except Exception as exc:
        yield _status_only(f"❌ Matching failed: {exc}")
        return

    # ── Stage 3: Generate summary ─────────────────────────────────────────────
    yield _status_only("Generating professional summary...")
    try:
        summary = generate_summary(parsed_jd, tailored)
    except Exception as exc:
        logger.warning("Summary generation failed (%s) — continuing without summary", exc)
        summary = ""

    # ── Stage 4: Rewrite bullets ──────────────────────────────────────────────
    bullet_count = (
        sum(len(e.bullets) for e in tailored.experiences)
        + sum(len(p.bullets) for p in tailored.projects)
    )
    yield _status_only(f"Rewriting {bullet_count} bullets ({level})...")
    try:
        tailored, rewritten = rewrite_content(tailored, parsed_jd, level)
    except Exception as exc:
        yield _status_only(f"❌ Rewriter failed: {exc}")
        return

    # ── Stage 5: ATS coverage ─────────────────────────────────────────────────
    yield _status_only("Computing ATS keyword coverage...")
    ats = ats_coverage(rewritten, parsed_jd, extra_text=summary)

    # ── Stage 6: Render PDF + plain text ─────────────────────────────────────
    yield _status_only("Rendering PDF...")
    company_safe = _SAFE.sub("_", parsed_jd.company)[:40]
    out_path = settings.output_dir / f"tailored_{company_safe}.pdf"
    txt_path = settings.output_dir / f"tailored_{company_safe}.txt"
    docx_path = settings.output_dir / f"tailored_{company_safe}.docx"

    try:
        pdf_path, trimmed = render_to_pdf(
            tailored, str(out_path), summary=summary, template_name=template_name
        )
    except OSError as exc:
        msg = str(exc)
        if "wkhtmltopdf" in msg.lower() or "No wkhtmltopdf" in msg:
            yield _status_only(
                "❌ wkhtmltopdf not found. "
                "Install the 64-bit Windows .exe from https://wkhtmltopdf.org/downloads.html "
                r"(default path: C:\Program Files\wkhtmltopdf\)."
            )
        else:
            yield _status_only(f"❌ PDF rendering failed: {exc}")
        return
    except Exception as exc:
        yield _status_only(f"❌ PDF rendering failed: {exc}")
        return

    # Plain text export
    try:
        plain_text = export_plain_text(tailored, summary, template_name)
        txt_path.write_text(plain_text, encoding="utf-8")
        txt_file_path = str(txt_path)
    except Exception as exc:
        logger.warning("Plain text export failed (%s) — skipping", exc)
        txt_file_path = None

    # Word document export
    try:
        export_docx(tailored, str(docx_path), summary)
        docx_file_path = str(docx_path)
    except Exception as exc:
        logger.warning("DOCX export failed (%s) — skipping", exc)
        docx_file_path = None

    # ── HTML preview (separate render — original content, no page trimming) ───
    raw_html = render_resume(tailored, summary, template_name)
    html_preview = _srcdoc_iframe(raw_html)

    # ── ATS coverage panel ────────────────────────────────────────────────────
    pct = ats.coverage_pct
    missing_count = len(ats.missing)
    color = "#16a34a" if pct >= 0.80 else "#ea580c" if pct >= 0.60 else "#dc2626"

    fit_gap = analyze_fit_gaps(ats.missing, resume)
    true_gap_count = len(fit_gap.true_gaps)

    # Role fit verdict
    if pct >= 0.80:
        verdict = "✅ <strong>Strong fit</strong> — good keyword overlap"
    elif pct >= 0.60 and true_gap_count <= 2:
        verdict = "✅ <strong>Decent fit</strong> — minor gaps, aggressive mode may help"
    elif pct < 0.60 and missing_count > 0 and true_gap_count > missing_count // 2:
        verdict = "⚠ <strong>Weak fit</strong> — core requirements missing from your background"
    else:
        verdict = "⚠ <strong>Low score</strong> but most keywords are in your resume — try aggressive mode"

    inflation_note = ""
    if ats.total_keywords > 25:
        inflation_note = (
            f"<p style='color:#92400e;font-size:0.9em;margin:4px 0 0'>"
            f"⚠ This JD produced {ats.total_keywords} ATS keywords (usually 15–25)"
            f" — score may be artificially low.</p>"
        )

    coverage_html = (
        f"<p style='margin:0 0 4px'>{verdict}</p>"
        f"<p style='font-size:1.15em;margin:0'>"
        f"<span style='color:{color};font-weight:700'>ATS Coverage: {pct:.0%}</span>"
        f" &nbsp;({ats.covered}/{ats.total_keywords} keywords matched)</p>"
        f"{inflation_note}"
    )

    keyword_rows = [
        [kw, "✓" if kw not in ats.missing else "✗"]
        for kw in parsed_jd.ats_keywords
    ]

    # Gap analysis block
    gap_parts: list[str] = []
    if fit_gap.true_gaps:
        gap_parts.append(
            "<div style='margin:8px 0 4px'>"
            "<span style='color:#dc2626;font-weight:600'>❌ Not in your resume: </span>"
            f"{', '.join(fit_gap.true_gaps)}"
            "<br><small style='color:#6b7280'>Genuine gaps — rewriting won't close them.</small></div>"
        )
    if fit_gap.buried:
        gap_parts.append(
            "<div style='margin:8px 0 4px'>"
            "<span style='color:#d97706;font-weight:600'>⚠ Present but not surfaced: </span>"
            f"{', '.join(fit_gap.buried)}"
            "<br><small style='color:#6b7280'>Try aggressive mode or add tags in master_resume.yaml.</small></div>"
        )
    gap_html_content = "".join(gap_parts)

    # Suggestion text — prepend "aggressive won't help" hint when most gaps are genuine
    suggestion_text = ats.suggestion
    if fit_gap.true_gaps and missing_count > 0 and true_gap_count > missing_count // 2:
        hint = (
            f"Most missing keywords ({true_gap_count}/{missing_count}) are not in your resume. "
            "Switching to aggressive mode won't help — this role may not be a strong fit."
        )
        suggestion_text = (hint + "\n\n" + ats.suggestion).strip() if ats.suggestion else hint

    # ── Honesty flags panel ───────────────────────────────────────────────────
    flagged = [r for r in rewritten if r.honesty_flag]
    if flagged:
        lines = [
            "### ⚠ Honesty Flags\n\n"
            "These rewrites may have stretched the truth — review before submitting.\n"
        ]
        for r in flagged:
            lines.append(f"**Original:** {r.original}\n\n**Rewritten:** {r.rewritten}\n\n---")
        honesty_text = "\n\n".join(lines)
    else:
        honesty_text = "✅ No honesty concerns flagged."

    # ── Bullet diff table ─────────────────────────────────────────────────────
    source_map = {sb.bullet.text: sb.bullet.source for sb in tailored.scored_bullets}
    diff_rows = [
        [source_map.get(r.original, "—"), r.original, r.rewritten]
        for r in rewritten
    ]

    # ── Save to history ───────────────────────────────────────────────────────
    try:
        save_run(parsed_jd, ats, str(pdf_path), jd_text, level)
    except Exception as exc:
        logger.warning("History save failed: %s", exc)

    # ── Final status ──────────────────────────────────────────────────────────
    trim_note = f" ({len(trimmed)} low-priority bullets trimmed for 1-page fit)" if trimmed else ""
    weak_fit_note = f" — ⚠ {true_gap_count} core skills not in your background" if true_gap_count > missing_count // 2 and true_gap_count > 0 and missing_count > 0 else ""
    status = f"✅ Done — {parsed_jd.job_title} @ {parsed_jd.company}{trim_note}{weak_fit_note}"

    yield (
        status,
        html_preview,
        str(pdf_path),
        txt_file_path,
        docx_file_path,
        coverage_html,
        keyword_rows,
        gap_html_content,
        gr.update(value=suggestion_text, visible=bool(suggestion_text)),
        honesty_text,
        diff_rows,
        gr.update(choices=_run_choices()),
        raw_html,   # html_store — seed with original for "Download Edited PDF" before any edits
        raw_html,   # original_html_state — saved for the Reset button
    )


def fetch_jd(url: str) -> tuple[str, str]:
    """Fetch JD text from a URL. Returns (jd_text, status_message)."""
    if not url or not url.strip():
        return "", "⚠ No URL entered."
    try:
        text = scrape_jd(url.strip())
        word_count = len(text.split())
        return text, f"✅ Fetched {word_count} words from URL."
    except ScrapingError as exc:
        return "", f"⚠ {exc} — copy the job posting text and paste it in the Job Description box below."
    except Exception as exc:
        return "", f"❌ Unexpected error: {exc} — paste the job description manually instead."


def load_history_run(run_id: str) -> tuple:
    """Load a previous run: restores JD, level, and files if still on disk."""
    _blank = ("", "moderate", None, None, None, "", "")
    if not run_id:
        return _blank
    try:
        from pathlib import Path as _Path
        r = load_run(run_id)

        pdf_path = r.get("pdf_path", "")
        pdf_out = pdf_path if pdf_path and _Path(pdf_path).exists() else None

        txt_path = pdf_path.replace(".pdf", ".txt") if pdf_path else ""
        txt_out = txt_path if txt_path and _Path(txt_path).exists() else None

        docx_path = pdf_path.replace(".pdf", ".docx") if pdf_path else ""
        docx_out = docx_path if docx_path and _Path(docx_path).exists() else None

        pct_val = r.get("ats_coverage_pct", 0)
        pct = f"{pct_val:.0%}"
        color = "#16a34a" if pct_val >= 0.80 else "#ea580c" if pct_val >= 0.60 else "#dc2626"
        ts = r["timestamp"][:10]
        file_note = "📄 PDF ready — download below" if pdf_out else "⚠ PDF file not found on disk"

        preview = (
            f"<div style='padding:32px 24px;text-align:center;color:#64748b'>"
            f"<div style='font-size:1.15em;font-weight:600;color:#1e293b;margin-bottom:6px'>"
            f"{r['company']} — {r['job_title']}</div>"
            f"<div style='margin-bottom:12px'>Generated {ts} &nbsp;|&nbsp; "
            f"<span style='color:{color};font-weight:600'>{pct} ATS</span></div>"
            f"<div style='display:inline-block;background:#f8fafc;border:1px solid #e2e8f0;"
            f"border-radius:8px;padding:14px 20px;font-size:.9em'>{file_note}<br>"
            f"<span style='color:#94a3b8;font-size:.85em'>Click <strong>Generate Resume</strong> "
            f"to rebuild the live preview</span></div></div>"
        )

        status = f"Loaded: {r['job_title']} @ {r['company']} ({ts})"
        return r["jd_text"], r["level"], pdf_out, txt_out, docx_out, preview, status
    except Exception:
        return _blank


# ── Gradio UI ─────────────────────────────────────────────────────────────────

_SIDEBAR_CSS = """
#sidebar-col {
    min-height: 100vh;
    padding: 0 !important;
}
.job-match-item {
    padding: 8px 4px;
    border-bottom: 1px solid #e2e8f0;
    font-size: 0.84em;
}
"""


def _job_matches_html() -> str:
    """Render history as a compact job application list."""
    runs = list_runs()
    if not runs:
        return (
            "<p style='color:#94a3b8;font-size:0.84em;padding:6px 4px'>"
            "No applications yet.<br>Generate a resume to track it here.</p>"
        )
    parts = []
    for r in runs:
        ts = r["timestamp"][:10]
        pct_val = r["ats_coverage_pct"]
        pct = f"{pct_val:.0%}"
        color = "#16a34a" if pct_val >= 0.80 else "#ea580c" if pct_val >= 0.60 else "#dc2626"
        parts.append(
            f"<div class='job-match-item'>"
            f"<div style='font-weight:500;color:#1e293b'>{r['company']}</div>"
            f"<div style='color:#64748b'>{r['job_title']}</div>"
            f"<div style='display:flex;justify-content:space-between;margin-top:2px'>"
            f"<span style='color:#94a3b8'>{ts}</span>"
            f"<span style='color:{color};font-weight:600'>{pct}</span>"
            f"</div></div>"
        )
    return "".join(parts)


def build_ui() -> gr.Blocks:
    with gr.Blocks(title="AI Resume Tailor", theme=gr.themes.Default(), css=_SIDEBAR_CSS, js=_JS_SETUP) as demo:

        with gr.Row(equal_height=False):

            # ── Sidebar ───────────────────────────────────────────────────────
            with gr.Column(scale=1, min_width=210, elem_id="sidebar-col"):
                gr.HTML("<div class='sidebar-title'>Resume Tailor AI</div>")

                with gr.Accordion("📁 Saved Resumes", open=False):
                    history_dd = gr.Dropdown(
                        choices=_run_choices(),
                        label="",
                        interactive=True,
                        container=False,
                    )
                    load_btn = gr.Button("Load", size="sm")

                with gr.Accordion("🎯 Job Matches", open=False):
                    job_matches_panel = gr.HTML(_job_matches_html())
                    refresh_matches_btn = gr.Button("Refresh", size="sm")

            # ── Main content (original layout) ────────────────────────────────
            with gr.Column(scale=4):
                gr.Markdown(
                    "# AI Resume Tailor\n"
                    "Paste a job description → get a tailored, ATS-optimized resume."
                )

                with gr.Row():
                    with gr.Column(scale=3):
                        with gr.Row():
                            url_input = gr.Textbox(
                                label="Job URL (optional)",
                                placeholder="Greenhouse, Lever, or company career page with ?gh_jid=…",
                                scale=4,
                            )
                            fetch_btn = gr.Button("Fetch JD", size="sm", scale=1)

                        jd_input = gr.Textbox(
                            label="Job Description",
                            placeholder="Paste the full job description here...",
                            lines=16,
                        )

                    with gr.Column(scale=1):
                        level_radio = gr.Radio(
                            choices=_LEVELS,
                            value="moderate",
                            label="Rewrite Aggressiveness",
                        )
                        gr.Markdown(
                            "**Conservative** — minor rephrasing only  \n"
                            "**Moderate** — echo JD language, reorder for relevance  \n"
                            "**Aggressive** — maximize keyword match, stretch framing"
                        )
                        template_radio = gr.Radio(
                            choices=list(_TEMPLATE_MAP.keys()),
                            value="clean-modern",
                            label="Template Style",
                        )
                        gr.Markdown(
                            "**clean-modern** — Calibri, navy headings  \n"
                            "**traditional** — Georgia serif, compact"
                        )
                        generate_btn = gr.Button("Generate Resume", variant="primary", size="lg")

                status_box = gr.Textbox(label="Status", interactive=False, lines=1, max_lines=2)

                with gr.Tabs():
                    with gr.Tab("Resume Preview"):
                        gr.HTML(
                            "<p style='color:#64748b;font-size:0.85em;margin:0 0 4px'>"
                            "Click anywhere in the preview to edit text inline. "
                            "Use <strong>Download Edited PDF</strong> to export your changes.</p>"
                        )
                        preview_html = gr.HTML()
                        with gr.Row():
                            pdf_file = gr.File(label="Download PDF (auto-trimmed)")
                            txt_file = gr.File(label="Download TXT")
                            docx_file = gr.File(label="Download DOCX (editable Word)")
                        with gr.Row():
                            reset_btn = gr.Button("↺ Reset to original", size="sm")
                            edit_pdf_btn = gr.Button("Download Edited PDF", size="sm", variant="primary")
                        edit_pdf_file = gr.File(label="Edited PDF")
                        html_store = gr.Textbox(
                            value="",
                            label="",
                            elem_id="resume-html-store",
                            visible=False,
                            interactive=True,
                        )
                        original_html_state = gr.State(value="")

                    with gr.Tab("ATS Coverage"):
                        coverage_md = gr.HTML()
                        coverage_table = gr.DataFrame(
                            headers=["Keyword", "Covered"],
                            interactive=False,
                            label="ATS Keywords",
                        )
                        gap_html = gr.HTML()
                        suggestion_box = gr.Textbox(
                            label="Fit Suggestion",
                            interactive=False,
                            visible=False,
                            lines=3,
                        )
                        gr.Markdown("### Honesty Flags")
                        honesty_md = gr.Markdown()

                    with gr.Tab("Bullet Review"):
                        gr.Markdown("Side-by-side diff of original vs. rewritten bullets.")
                        diff_table = gr.DataFrame(
                            headers=["Source", "Original", "Rewritten"],
                            interactive=False,
                            label="Bullet Diff",
                            wrap=True,
                        )

        # ── Wire-up ───────────────────────────────────────────────────────────
        _outputs = [
            status_box,
            preview_html,
            pdf_file,
            txt_file,
            docx_file,
            coverage_md,
            coverage_table,
            gap_html,
            suggestion_box,
            honesty_md,
            diff_table,
            history_dd,
            html_store,
            original_html_state,
        ]

        generate_btn.click(
            fn=run_pipeline,
            inputs=[jd_input, level_radio, template_radio],
            outputs=_outputs,
        ).then(
            fn=_job_matches_html,
            inputs=[],
            outputs=[job_matches_panel],
        )

        fetch_btn.click(
            fn=fetch_jd,
            inputs=[url_input],
            outputs=[jd_input, status_box],
        )

        load_btn.click(
            fn=load_history_run,
            inputs=[history_dd],
            outputs=[jd_input, level_radio, pdf_file, txt_file, docx_file, preview_html, status_box],
        )

        refresh_matches_btn.click(
            fn=_job_matches_html,
            inputs=[],
            outputs=[job_matches_panel],
        )

        reset_btn.click(
            fn=_reset_preview,
            inputs=[original_html_state],
            outputs=[preview_html, html_store],
        )

        edit_pdf_btn.click(
            fn=render_edited_pdf,
            inputs=[html_store],
            outputs=[edit_pdf_file],
        )

    return demo


if __name__ == "__main__":
    demo = build_ui()
    demo.launch(inbrowser=True)
