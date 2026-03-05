"""NavAgent configuration — loaded from .env"""
from __future__ import annotations

import os
from pathlib import Path
from pydantic import BaseModel
from dotenv import load_dotenv


class Settings(BaseModel):
    # Server
    host: str = "127.0.0.1"
    port: int = 8501

    # Data
    data_dir: Path = Path("./data")
    chroma_dir: Path = Path("./data/chroma")

    # APIs
    openai_api_key: str
    google_maps_api_key: str
    openweather_api_key: str

    # LLM
    llm_model: str = "gpt-4o"
    llm_model_cheap: str = "gpt-4o"
    llm_temperature: float = 0.2

    # Reliability
    cache_ttl_seconds: int = 600
    rate_limit_qps: int = 8
    cb_fail_threshold: int = 5
    cb_reset_seconds: int = 20

    # Logging
    log_level: str = "INFO"

    # RAG
    embedding_model: str = "text-embedding-3-small"
    rag_top_k: int = 20

    # Webook scraper
    webook_timeout_s: int = 30
    webook_retries: int = 2


_SETTINGS: Settings | None = None


def get_settings() -> Settings:
    global _SETTINGS
    if _SETTINGS is not None:
        return _SETTINGS

    # Try loading from .env in project root and parent directories
    for candidate in [
        Path.cwd() / ".env",
        Path(__file__).parents[3] / ".env",
        Path(__file__).parents[2] / ".env",
    ]:
        if candidate.exists():
            load_dotenv(candidate, override=False)
            break
    else:
        load_dotenv(override=False)

    def _need(name: str) -> str:
        v = os.getenv(name, "")
        if not v:
            raise EnvironmentError(
                f"Missing required environment variable: {name}\n"
                f"Please copy .env.example to .env and fill in your API keys."
            )
        return v

    data_dir = Path(os.getenv("NAVAGENT_DATA_DIR", "./data"))
    data_dir.mkdir(parents=True, exist_ok=True)
    chroma_dir = data_dir / "chroma"
    chroma_dir.mkdir(parents=True, exist_ok=True)

    _SETTINGS = Settings(
        host=os.getenv("NAVAGENT_HOST", "127.0.0.1"),
        port=int(os.getenv("NAVAGENT_PORT", "8501")),
        data_dir=data_dir,
        chroma_dir=chroma_dir,
        openai_api_key=_need("OPENAI_API_KEY"),
        google_maps_api_key=_need("GOOGLE_MAPS_API_KEY"),
        openweather_api_key=_need("OPENWEATHER_API_KEY"),
        llm_model=os.getenv("NAVAGENT_LLM_MODEL", "gpt-4o"),
        llm_model_cheap=os.getenv("NAVAGENT_LLM_MODEL_CHEAP", "gpt-4o"),
        llm_temperature=float(os.getenv("NAVAGENT_LLM_TEMPERATURE", "0.2")),
        cache_ttl_seconds=int(os.getenv("NAVAGENT_CACHE_TTL_SECONDS", "600")),
        rate_limit_qps=int(os.getenv("NAVAGENT_RATE_LIMIT_QPS", "8")),
        cb_fail_threshold=int(os.getenv("NAVAGENT_CB_FAIL_THRESHOLD", "5")),
        cb_reset_seconds=int(os.getenv("NAVAGENT_CB_RESET_SECONDS", "20")),
        log_level=os.getenv("NAVAGENT_LOG_LEVEL", "INFO"),
        embedding_model=os.getenv("NAVAGENT_EMBEDDING_MODEL", "text-embedding-3-small"),
        rag_top_k=int(os.getenv("NAVAGENT_RAG_TOP_K", "20")),
        webook_timeout_s=int(os.getenv("NAVAGENT_WEBOOK_TIMEOUT_S", "30")),
        webook_retries=int(os.getenv("NAVAGENT_WEBOOK_RETRIES", "2")),
    )
    return _SETTINGS
