"""Scrape job description text from a URL.

Supported:
  - Greenhouse job boards (boards.greenhouse.io/…)
  - Greenhouse embedded on company sites (any domain with ?gh_jid=… param)
  - Lever job boards (jobs.lever.co/…)
  - Generic HTML pages (best-effort)

LinkedIn is explicitly blocked (requires JS + authentication).
"""

from __future__ import annotations
import html
import re
from urllib.parse import urlparse, parse_qs

import requests
from bs4 import BeautifulSoup


class ScrapingError(Exception):
    pass


_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
}
_TIMEOUT = 15
_MIN_LENGTH = 200


def _fetch(url: str) -> BeautifulSoup:
    try:
        resp = requests.get(url, headers=_HEADERS, timeout=_TIMEOUT)
        resp.raise_for_status()
    except requests.RequestException as exc:
        raise ScrapingError(f"Could not fetch page: {exc}") from exc
    return BeautifulSoup(resp.text, "html.parser")


def _clean(el) -> str:
    if el is None:
        return ""
    lines = [line.strip() for line in el.get_text(separator="\n").splitlines()]
    return "\n".join(l for l in lines if l)


def _scrape_greenhouse(soup: BeautifulSoup) -> str:
    el = soup.select_one("#content")
    if el:
        text = _clean(el)
        if len(text) >= _MIN_LENGTH:
            return text
    raise ScrapingError("Could not find job content on this Greenhouse page.")


def _scrape_lever(soup: BeautifulSoup) -> str:
    el = soup.select_one(".posting-page")
    if el:
        text = _clean(el)
        if len(text) >= _MIN_LENGTH:
            return text
    raise ScrapingError("Could not find job content on this Lever page.")


def _find_greenhouse_token(soup: BeautifulSoup, host: str) -> str | None:
    """Extract Greenhouse board token from a page that embeds a Greenhouse widget."""
    # Pattern 1: <script src="...boards.greenhouse.io/embed/job_board/js?for=TOKEN...">
    for tag in soup.find_all("script", src=True):
        src = tag.get("src", "")
        if "greenhouse.io" in src:
            m = re.search(r"[?&]for=([^&\"']+)", src)
            if m:
                return m.group(1)

    # Pattern 2: board_token in inline script (JSON config objects)
    for tag in soup.find_all("script"):
        text = tag.get_text()
        m = re.search(r"""board_token["']?\s*[:=]\s*["']([^"']+)["']""", text)
        if m:
            return m.group(1)
        # Grnhse / greenhouse JS config: "for": "TOKEN"
        m = re.search(r"""["']for["']\s*:\s*["']([^"']+)["']""", text)
        if m:
            return m.group(1)

    # Pattern 3: iframe src containing greenhouse.io
    for tag in soup.find_all("iframe", src=True):
        src = tag.get("src", "")
        if "greenhouse.io" in src:
            m = re.search(r"[?&]for=([^&\"'#]+)", src)
            if m:
                return m.group(1)
            m = re.search(r"greenhouse\.io/([^/?#\"']+)", src)
            if m:
                return m.group(1)

    # Last resort: derive token from domain (e.g., pathai.com → pathai)
    parts = host.split(".")
    if len(parts) >= 2:
        return parts[-2]  # second-to-last label (works for company.com, company.io, etc.)
    return None


def _scrape_greenhouse_api(job_id: str, board_token: str) -> str:
    """Fetch job description from the public Greenhouse boards API."""
    api_url = f"https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs/{job_id}"
    try:
        resp = requests.get(api_url, headers=_HEADERS, timeout=_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
    except requests.HTTPError as exc:
        raise ScrapingError(
            f"Greenhouse API returned {exc.response.status_code} for board '{board_token}'. "
            "The board token may be wrong — try copying the job description manually."
        ) from exc
    except (requests.RequestException, ValueError) as exc:
        raise ScrapingError(f"Greenhouse API request failed: {exc}") from exc

    title = data.get("title", "")
    content_html = data.get("content", "")

    if not content_html:
        raise ScrapingError("Greenhouse API returned no job content.")

    # Greenhouse API returns HTML-escaped HTML (e.g., &lt;h2&gt;) — unescape first
    content_soup = BeautifulSoup(html.unescape(content_html), "html.parser")
    content_text = _clean(content_soup)

    result = f"{title}\n\n{content_text}" if title else content_text
    if len(result) < _MIN_LENGTH:
        raise ScrapingError("Greenhouse API content was too short — may be a stub listing.")
    return result


def _scrape_amazon(soup: BeautifulSoup) -> str:
    title_el = soup.select_one("h1.title, h1")
    title = title_el.get_text(strip=True) if title_el else ""
    el = soup.select_one("#job-detail-body")
    if el:
        for tag in el.find_all(["script", "style", "nav"]):
            tag.decompose()
        text = _clean(el)
        if len(text) >= _MIN_LENGTH:
            return f"{title}\n\n{text}" if title else text
    raise ScrapingError("Could not find job content on this Amazon Jobs page.")


def _scrape_generic(soup: BeautifulSoup) -> str:
    # Strip navigation and chrome before looking for content
    for tag in soup.find_all(["nav", "header", "footer", "script", "style", "noscript"]):
        tag.decompose()

    candidates = [
        "main",
        "[role='main']",
        "article",
        "#job-detail-body",
        ".job-description",
        "#job-description",
        ".job-details",
        "#job-details",
        ".description",
        "section",
        "body",
    ]
    for selector in candidates:
        el = soup.select_one(selector)
        if el:
            text = _clean(el)
            if len(text) >= _MIN_LENGTH:
                return text
    raise ScrapingError(
        "Could not extract job description from this page. "
        "Try copying and pasting the text manually."
    )


def scrape_jd(url: str) -> str:
    """
    Fetch and return raw job description text from a URL.

    Raises ScrapingError on failure or for unsupported sites (e.g., LinkedIn).
    """
    parsed_url = urlparse(url.strip())
    host = parsed_url.netloc.lower().lstrip("www.")
    query_params = parse_qs(parsed_url.query)

    _JS_ONLY_SITES = {
        "myworkdayjobs.com": "Workday",
        "taleo.net": "Taleo",
        "icims.com": "iCIMS",
        "successfactors.com": "SAP SuccessFactors",
        "smartrecruiters.com": "SmartRecruiters",
        "campus-talent.alibaba.com": "Alibaba Campus",
        "alibaba.com": "Alibaba",
    }
    for domain_key, platform_name in _JS_ONLY_SITES.items():
        if domain_key in host:
            raise ScrapingError(
                f"{platform_name} job pages are rendered entirely in JavaScript and can't be scraped automatically. "
                "Please open the page in your browser, copy the full job description, and paste it manually."
            )

    if "linkedin.com" in host:
        raise ScrapingError(
            "LinkedIn job pages can't be scraped automatically — "
            "please copy and paste the job description text manually."
        )

    soup = _fetch(url)

    # Direct Greenhouse job board (boards.greenhouse.io)
    if "greenhouse.io" in host:
        return _scrape_greenhouse(soup)

    # Direct Lever job board (jobs.lever.co)
    if "lever.co" in host:
        return _scrape_lever(soup)

    # Amazon Jobs
    if "amazon.jobs" in host:
        return _scrape_amazon(soup)

    # Greenhouse embedded on a company's own domain (?gh_jid=… in URL)
    # The job content is loaded via JS widget — we go straight to the public API.
    if "gh_jid" in query_params:
        job_id = query_params["gh_jid"][0]
        board_token = _find_greenhouse_token(soup, host)
        if board_token:
            return _scrape_greenhouse_api(job_id, board_token)
        raise ScrapingError(
            "Could not determine the Greenhouse board token for this page. "
            "Try copying and pasting the job description manually."
        )

    # Lever embedded on a company's own domain (?lever-job-id=… in URL)
    lever_keys = {"lever-job-id", "lever_job_id", "jobId"}
    matched_lever_keys = lever_keys & set(query_params)
    if matched_lever_keys:
        # Lever's embed also loads via JS; generic scraper rarely works here
        # Fall through to generic — Lever API is authenticated, so no clean equivalent
        pass

    return _scrape_generic(soup)
