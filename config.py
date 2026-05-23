from pathlib import Path
from pydantic_settings import BaseSettings
from pydantic import Field

BASE_DIR = Path(__file__).parent


class Settings(BaseSettings):
    # LLM provider selection
    llm_provider: str = Field(default="groq", pattern="^(groq|ollama)$")

    # Groq
    groq_api_key: str = Field(default="")
    groq_base_url: str = Field(default="https://api.groq.com/openai/v1")
    groq_model: str = Field(default="llama-3.1-8b-instant")

    # Ollama
    ollama_base_url: str = Field(default="http://localhost:11434/v1")
    ollama_model: str = Field(default="llama3.1:8b")

    # Generation
    temperature: float = Field(default=0.7)
    max_tokens: int = Field(default=2048)

    # Paths
    master_resume_path: Path = Field(default=BASE_DIR / ".." / "master_resume.yaml")
    output_dir: Path = Field(default=BASE_DIR / "output")
    template_dir: Path = Field(default=BASE_DIR / "templates")
    prompts_dir: Path = Field(default=BASE_DIR / "prompts")

    # PDF renderer — leave empty to auto-detect (Windows default path or PATH)
    wkhtmltopdf_path: str = Field(default="")

    model_config = {"env_file": BASE_DIR / ".env", "env_file_encoding": "utf-8"}

    @property
    def active_model(self) -> str:
        return self.groq_model if self.llm_provider == "groq" else self.ollama_model

    @property
    def active_base_url(self) -> str:
        return self.groq_base_url if self.llm_provider == "groq" else self.ollama_base_url

    @property
    def active_api_key(self) -> str:
        # Ollama doesn't require a real key but the openai SDK needs something non-empty
        return self.groq_api_key if self.llm_provider == "groq" else "ollama"


settings = Settings()
