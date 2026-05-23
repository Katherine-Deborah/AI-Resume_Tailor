import time
import logging
from openai import OpenAI, APIError, APITimeoutError, RateLimitError
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type
from config import settings

logger = logging.getLogger(__name__)

_groq_client: OpenAI | None = None
_ollama_client: OpenAI | None = None


def _get_groq_client() -> OpenAI:
    global _groq_client
    if _groq_client is None:
        _groq_client = OpenAI(
            api_key=settings.groq_api_key,
            base_url=settings.groq_base_url,
            timeout=120.0,
        )
    return _groq_client


def _get_ollama_client() -> OpenAI:
    global _ollama_client
    if _ollama_client is None:
        _ollama_client = OpenAI(
            api_key="ollama",
            base_url=settings.ollama_base_url,
            timeout=300.0,  # first load can be slow
        )
    return _ollama_client


def _call(
    client: OpenAI,
    model: str,
    provider_label: str,
    system_prompt: str,
    user_prompt: str,
    temperature: float,
    json_mode: bool,
) -> str:
    t0 = time.monotonic()
    kwargs: dict = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": temperature,
        "max_tokens": settings.max_tokens,
    }
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}

    response = client.chat.completions.create(**kwargs)
    elapsed = time.monotonic() - t0

    usage = response.usage
    logger.debug(
        "LLM call | provider=%s model=%s prompt_tokens=%s completion_tokens=%s latency=%.2fs",
        provider_label,
        model,
        usage.prompt_tokens if usage else "?",
        usage.completion_tokens if usage else "?",
        elapsed,
    )
    return response.choices[0].message.content or ""


# RateLimitError is intentionally excluded: we want it to surface immediately
# so generate() can fall back to Ollama rather than burning retries.
@retry(
    retry=retry_if_exception_type((APIError, APITimeoutError)),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=30),
    reraise=True,
)
def _call_with_retry(
    client: OpenAI,
    model: str,
    provider_label: str,
    system_prompt: str,
    user_prompt: str,
    temperature: float,
    json_mode: bool,
) -> str:
    return _call(client, model, provider_label, system_prompt, user_prompt, temperature, json_mode)


def generate(
    system_prompt: str,
    user_prompt: str,
    temperature: float | None = None,
    json_mode: bool = False,
) -> str:
    temp = temperature if temperature is not None else settings.temperature

    if settings.llm_provider == "ollama":
        return _call_with_retry(
            _get_ollama_client(), settings.ollama_model, "ollama",
            system_prompt, user_prompt, temp, json_mode,
        )

    # Groq primary — fall back to Ollama on rate limit
    try:
        return _call_with_retry(
            _get_groq_client(), settings.groq_model, "groq",
            system_prompt, user_prompt, temp, json_mode,
        )
    except RateLimitError as exc:
        logger.warning("Groq rate limit hit — falling back to Ollama (%s)", exc)
        return _call_with_retry(
            _get_ollama_client(), settings.ollama_model, "ollama",
            system_prompt, user_prompt, temp, json_mode,
        )
