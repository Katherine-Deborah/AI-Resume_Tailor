# How This Was Built

## The Problem

Tailoring a resume for each job posting is time-consuming and easy to get wrong — keywords get missed, bullets aren't framed for the role, and it's hard to know if the result will pass an ATS filter. The goal was to automate this end-to-end while keeping the output honest and the process transparent.

---

## Pipeline Design

The core of the project is a 7-stage pipeline that turns a raw job description into a tailored PDF:

```
Job Description (text or URL)
        │
        ▼
  1. JD Parsing          — LLM extracts: role, company, required skills, ATS keywords
        │
        ▼
  2. Resume Loading       — Reads structured YAML master resume (experiences, projects, bullets)
        │
        ▼
  3. Two-Pass Matching    — Tag pre-filter shortlists bullets by domain,
                            then LLM scores each for semantic relevance (1–10)
        │
        ▼
  4. Summary Generation   — LLM writes a targeted professional summary from matched content
        │
        ▼
  5. Bullet Rewriting     — LLM rewrites top bullets to echo JD language;
                            flags rewrites that stretch the truth
        │
        ▼
  6. ATS Coverage         — Checks keyword overlap, identifies genuine skill gaps
                            vs. skills that exist but aren't surfaced
        │
        ▼
  7. PDF Rendering        — Jinja2 → HTML → wkhtmltopdf; iteratively trims
                            low-priority bullets to enforce a one-page limit
```

---

## Key Technical Decisions

**YAML for the master resume** — human-readable, diff-able, and easy to extend. Each bullet has free-form tags (e.g. `[ml, fastapi, backend]`) that drive the pre-filter step without requiring a fixed taxonomy.

**Two-pass matching instead of pure LLM scoring** — sending every bullet to the LLM for every job description is slow and expensive. The tag pre-filter cuts the candidate set by ~70% before LLM scoring, keeping latency under 20 seconds.

**Groq + Ollama as interchangeable backends** — both expose an OpenAI-compatible API, so switching providers is a one-line config change. Groq auto-falls back to Ollama on rate limits.

**Honesty flags** — the rewriter is explicitly prompted to flag rewrites that go beyond reasonable framing. These surface in the UI so the user can review before submitting.

**Fit gap analysis** — distinguishes between keywords that are genuinely absent from the resume vs. skills that exist but aren't being surfaced. This prevents the UI from suggesting aggressive rewriting when the real issue is a background mismatch.

---

## Development Process

Built incrementally across 10 sessions, each adding one functional layer with acceptance tests before moving on:

| Session | What was built |
|---------|---------------|
| 1 | Project scaffold — LLM abstraction, YAML resume parser, Pydantic models |
| 2 | JD parser — extracts structured requirements and ATS keywords from raw text |
| 3 | Two-pass matcher — tag pre-filter + LLM semantic scoring |
| 4 | Bullet rewriter — three aggressiveness levels, ATS coverage report |
| 5 | PDF renderer — HTML template → wkhtmltopdf, one-page enforcement |
| 6 | Gradio UI — streaming status updates, tabbed output (preview / ATS / diff) |
| 7 | Quality tuning — fixed tagline stuffing, generic summaries, over-inflation |
| 8 | Polish — URL scraper, plain-text export, run history, second template |
| 9 | Scraper overhaul — Greenhouse API, Amazon Jobs, JS-only site detection |
| 10 | Failure feedback — fit gap analysis, role fit verdicts, inflation warnings |

Each session started from a failing acceptance test and ended with that test passing — no layer was considered done until it was verified end-to-end.

---

## Challenges Worth Noting

**JS-rendered job pages** — most ATS platforms (Workday, Greenhouse, etc.) serve job descriptions via JavaScript. The scraper detects this case and tells the user to paste manually rather than silently returning garbage.

**One-page PDF enforcement** — wkhtmltopdf doesn't reflow content to fit a page. The renderer solves this by iteratively removing the lowest-scored bullet and re-rendering until the PDF fits one page.

**Keeping rewrites honest** — early versions of the rewrite prompt produced bullets that were technically plausible but would be hard to defend in an interview. A dedicated honesty-flag instruction was added to the prompt after catching several examples during quality eval.
