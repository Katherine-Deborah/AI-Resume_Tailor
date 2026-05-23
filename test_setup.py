"""Session 1 verification: confirms resume loads correctly and LLM is reachable."""
import io
import logging
import sys

# Force UTF-8 output on Windows terminals
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

from config import settings
from resume_parser import load_resume, get_all_bullets, get_all_tags, get_skills_flat
import llm_provider

logging.basicConfig(level=logging.DEBUG, format="%(levelname)s %(name)s: %(message)s")


def test_resume():
    print("\n--- Resume Parser ---")
    resume = load_resume(settings.master_resume_path)

    bullets = get_all_bullets(resume)
    tags = get_all_tags(resume)
    skills = get_skills_flat(resume)

    print(f"  Candidate:   {resume.header.name}")
    print(f"  Experiences: {len(resume.experiences)}")
    print(f"  Projects:    {len(resume.projects)}")
    print(f"  Bullets:     {len(bullets)}")
    print(f"  Unique tags: {len(tags)}")
    print(f"  Skills:      {len(skills)}")
    print(f"  Tags: {sorted(tags)}")

    missing_source = [b for b in bullets if not b.source]
    if missing_source:
        print(f"  WARNING: {len(missing_source)} bullets missing source context")
    else:
        print("  OK: All bullets have source context")

    return resume


def test_llm():
    print(f"\n--- LLM Provider: {settings.llm_provider} / {settings.active_model} ---")
    if settings.llm_provider == "groq" and not settings.groq_api_key:
        print("  SKIP: GROQ_API_KEY not set in .env")
        print("  Get a free key at https://console.groq.com")
        return

    response = llm_provider.generate(
        system_prompt="You are a helpful assistant.",
        user_prompt="Say hello in exactly one sentence.",
    )
    print(f"  Response: {response.strip()}")
    print("  OK: LLM round-trip successful")


if __name__ == "__main__":
    test_resume()
    test_llm()
    print("\nSession 1 setup complete.\n")
