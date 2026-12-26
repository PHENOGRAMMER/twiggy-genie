from dataclasses import dataclass
from pathlib import Path
import os

from dotenv import load_dotenv


BACKEND_ROOT = Path(__file__).resolve().parents[3]

ENV_FILE = BACKEND_ROOT / ".env"

load_dotenv(ENV_FILE)


@dataclass(frozen=True)
class Settings:
    database_host: str
    database_port: int
    database_name: str
    database_user: str
    database_password: str
    llm_base_url: str | None
    llm_api_key: str | None
    llm_model: str | None
    llm_timeout_seconds: float


def load_settings() -> Settings:
    """Load and validate database configuration."""

    required_variables = [
        "DB_HOST",
        "DB_PORT",
        "DB_NAME",
        "DB_USER",
        "DB_PASSWORD",
    ]

    missing = [
        variable
        for variable in required_variables
        if not os.getenv(variable)
    ]

    if missing:
        raise RuntimeError(
            f"Missing environment variables: {', '.join(missing)}. "
            f"Check your .env file at {ENV_FILE}"
        )

    try:
        database_port = int(os.environ["DB_PORT"])
    except ValueError as exc:
        raise RuntimeError("DB_PORT must be an integer.") from exc

    if not 1 <= database_port <= 65535:
        raise RuntimeError("DB_PORT must be between 1 and 65535.")

    try:
        llm_timeout_seconds = float(
            os.getenv("LLM_TIMEOUT_SECONDS", "45")
        )
    except ValueError as exc:
        raise RuntimeError(
            "LLM_TIMEOUT_SECONDS must be a number."
        ) from exc

    if not 5 <= llm_timeout_seconds <= 180:
        raise RuntimeError(
            "LLM_TIMEOUT_SECONDS must be between 5 and 180."
        )

    return Settings(
        database_host=os.environ["DB_HOST"],
        database_port=database_port,
        database_name=os.environ["DB_NAME"],
        database_user=os.environ["DB_USER"],
        database_password=os.environ["DB_PASSWORD"],
        llm_base_url=(os.getenv("LLM_BASE_URL") or "").strip() or None,
        llm_api_key=(os.getenv("LLM_API_KEY") or "").strip() or None,
        llm_model=(os.getenv("LLM_MODEL") or "").strip() or None,
        llm_timeout_seconds=llm_timeout_seconds,
    )


settings = load_settings()
