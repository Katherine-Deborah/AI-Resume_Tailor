# AI Resume Tailor

A local AI pipeline that reads a job description and generates a tailored, ATS-optimized resume from your master resume file. Everything runs on your machine — your resume data never leaves your system.

---

## How it works

1. Paste a job description (or paste a URL and let the scraper fetch it)
2. The pipeline parses the JD, scores your resume bullets for relevance, rewrites them to match the role's language, and renders a polished one-page PDF
3. An ATS coverage panel shows which keywords are matched, which are missing, and whether the gap is genuine or just a framing issue

---

## Prerequisites

### 1. Python 3.10 or later
Download from [python.org](https://www.python.org/downloads/)

### 2. wkhtmltopdf (PDF renderer)
- **Windows**: Download the 64-bit installer from [wkhtmltopdf.org/downloads.html](https://wkhtmltopdf.org/downloads.html). The default install path (`C:\Program Files\wkhtmltopdf\`) is auto-detected — no extra config needed.
- **macOS**: `brew install wkhtmltopdf`
- **Linux**: `sudo apt-get install wkhtmltopdf`

### 3. An LLM — pick one:

**Option A — Groq (recommended, free tier):**
- Sign up at [console.groq.com](https://console.groq.com) and create an API key
- Uses `llama-3.1-8b-instant` by default; fast and free under normal usage

**Option B — Ollama (fully local, no API key):**
```bash
# Install Ollama, then pull the model
ollama pull llama3.1:8b
ollama serve       # keep this running in a separate terminal
```

---

## Installation

```bash
# 1. Clone the repo
git clone https://github.com/Katherine-Deborah/AI-Resume_Tailor.git
cd AI-Resume_Tailor

# 2. Install dependencies
pip install -r requirements.txt

# 3. Set up environment variables
cp .env.example .env
# Edit .env and fill in your GROQ_API_KEY (or switch to Ollama)
```

---

## Setting up your master resume

The app reads your resume from a YAML file. By default it looks for `master_resume.yaml` **one directory above the project folder**:

```
parent-folder/
  master_resume.yaml      ← goes here by default
  AI-Resume_Tailor/
    app.py
    ...
```

To use a different path, set `MASTER_RESUME_PATH` in your `.env`:
```
MASTER_RESUME_PATH=/absolute/path/to/your/master_resume.yaml
```

### YAML structure

```yaml
header:
  name: Your Name
  email: you@example.com
  linkedin: linkedin.com/in/your-profile
  github: github.com/your-handle
  portfolio: yoursite.com          # optional

education:
  - school: University Name
    degree: M.S. in Computer Science
    location: City, State
    dates: May 2025
    coursework:
      - Machine Learning
      - Algorithms

experiences:
  - company: Company Name
    role: Software Engineer
    location: City, State
    dates: Jan 2023 – Present
    bullets:
      - text: "Built X using Y, resulting in Z% improvement"
        tags: [python, backend, ml]
      - text: "Led migration of legacy system to microservices architecture"
        tags: [backend, architecture, devops]

projects:
  - name: Project Name
    github: https://github.com/you/project      # optional
    bullets:
      - text: "Trained a transformer model on 10M tokens achieving 94% accuracy"
        tags: [ml, nlp, pytorch]
      - text: "Built REST API serving 1k+ requests/day with <50ms p99 latency"
        tags: [backend, fastapi, python]

skills:
  Languages: [Python, SQL, JavaScript, Go]
  Frameworks: [FastAPI, React, PyTorch, scikit-learn]
  Tools: [Docker, PostgreSQL, Redis, Git]
  Cloud: [AWS, GCP]
```

**Tags** are used for pre-filtering: the matcher uses them to shortlist bullets before LLM scoring. Any string works — keep them consistent across bullets. Common ones: `ml`, `nlp`, `cv`, `backend`, `frontend`, `data`, `fullstack`, `mlops`, `research`.

---

## Running the app

```bash
python app.py
```

Opens the UI at [http://localhost:7860](http://localhost:7860).

---

## Usage

1. **Paste a job description** into the text box, or enter a job posting URL and click **Fetch JD** (works with Greenhouse, Lever, and most company career pages)
2. **Set Rewrite Aggressiveness:**
   - **Conservative** — minor rephrasing only, preserves your original wording
   - **Moderate** — echoes the JD's language, reorders bullets for relevance
   - **Aggressive** — maximizes ATS keyword overlap, stretches framing where plausible
3. **Choose a template** — Clean Modern (Calibri, navy headings) or Traditional (Georgia serif)
4. Click **Generate Resume** — the pipeline runs in ~10–20 seconds
5. Review the output across three tabs:
   - **Resume Preview** — live HTML view of the tailored resume
   - **ATS Coverage** — keyword match rate, gap analysis, honesty flags on stretched rewrites
   - **Bullet Review** — side-by-side diff of original vs. rewritten bullets
6. Download the **PDF** or **plain text** version from the Preview tab

Previous runs are saved automatically. Access them under **Saved Resumes** in the sidebar — loading a saved run restores the JD and downloads the original PDF without re-running the pipeline.

---

## Configuration reference

All settings go in your `.env` file (see `.env.example` for a template):

| Variable | Default | Description |
|---|---|---|
| `LLM_PROVIDER` | `groq` | `groq` or `ollama` |
| `GROQ_API_KEY` | — | Required when using Groq |
| `GROQ_MODEL` | `llama-3.1-8b-instant` | Any Groq-hosted model |
| `OLLAMA_MODEL` | `llama3.1:8b` | Any locally pulled Ollama model |
| `OLLAMA_BASE_URL` | `http://localhost:11434/v1` | Ollama API endpoint |
| `MASTER_RESUME_PATH` | `../master_resume.yaml` | Path to your resume YAML |
| `WKHTMLTOPDF_PATH` | auto-detect | Override only if binary is in a non-standard location |

When Groq is selected and hits a rate limit, the pipeline automatically falls back to Ollama if it's running.

---

## Running the tests

Each test file validates one layer of the pipeline:

```bash
python test_setup.py       # resume loading + LLM connectivity
python test_jd_parser.py   # JD parsing on 3 sample postings
python test_matcher.py     # two-pass bullet matching + scoring
python test_rewriter.py    # bullet rewriting + ATS coverage
python test_renderer.py    # PDF generation
python test_quality.py     # full pipeline quality eval across 5 JDs (~50 LLM calls)
```

Run `test_setup.py` first — it confirms your environment is wired up correctly before you run the heavier tests.
