"""Persist and retrieve pipeline run history as JSON files in output/history/."""

from __future__ import annotations
import json
import re
from datetime import datetime
from pathlib import Path

from config import settings

_SAFE = re.compile(r"[^a-zA-Z0-9_-]")


def _history_dir() -> Path:
    d = settings.output_dir / "history"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_run(parsed_jd, ats, pdf_path: str, jd_text: str, level: str) -> str:
    """Save a completed run to disk. Returns the run_id."""
    ts = datetime.now()
    company_safe = _SAFE.sub("_", parsed_jd.company)[:30]
    run_id = f"{ts.strftime('%Y%m%d_%H%M%S')}_{company_safe}"

    data = {
        "run_id": run_id,
        "timestamp": ts.isoformat(),
        "company": parsed_jd.company,
        "job_title": parsed_jd.job_title,
        "level": level,
        "ats_coverage_pct": ats.coverage_pct,
        "ats_covered": ats.covered,
        "ats_total": ats.total_keywords,
        "pdf_path": str(pdf_path),
        "jd_text": jd_text,
    }

    (_history_dir() / f"{run_id}.json").write_text(
        json.dumps(data, indent=2), encoding="utf-8"
    )
    return run_id


def list_runs() -> list[dict]:
    """Return all saved runs sorted most-recent first."""
    runs = []
    for f in sorted(_history_dir().glob("*.json"), reverse=True):
        try:
            runs.append(json.loads(f.read_text(encoding="utf-8")))
        except Exception:
            pass
    return runs


def load_run(run_id: str) -> dict:
    """Load a run by run_id. Raises FileNotFoundError if not found."""
    path = _history_dir() / f"{run_id}.json"
    return json.loads(path.read_text(encoding="utf-8"))
