from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"


# Mean lat/lng of each city's 20 restaurants (used when user address has no coordinates)
CITY_CENTROIDS: dict[str, tuple[float, float]] = {
    "bengaluru": (12.968014, 77.587095),
    "mumbai": (19.058968, 72.878222),
    "delhi": (28.622484, 77.214566),
    "hyderabad": (17.389227, 78.480360),
    "chennai": (13.068929, 80.274671),
    "pune": (18.511590, 73.874473),
}

CANONICAL_CITIES: dict[str, str] = {
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "mumbai": "Mumbai",
    "delhi": "Delhi",
    "new delhi": "Delhi",
    "hyderabad": "Hyderabad",
    "chennai": "Chennai",
    "pune": "Pune",
}


class Settings(BaseSettings):
    database_url: str = f"sqlite+aiosqlite:///{BASE_DIR / 'twiggy.db'}"
    jwt_secret: str = "dev-secret-change-in-prod"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 1440

    llm_api_key: str = ""
    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_model: str = "openai/gpt-oss-120b"

    # Separate TPM buckets on Groq free tier; used automatically if primary hits 429
    llm_fallback_models: str = "llama-3.3-70b-versatile,qwen/qwen3-32b"
    llm_timeout_seconds: float = 30.0
    llm_max_tokens: int = 700
    llm_max_retries: int = 3

    frontend_url: str = "http://localhost:5173"
    high_value_threshold: int = 2000
    confirmation_ttl_seconds: int = 300  # 5 minutes

    model_config = SettingsConfigDict(env_file = str(BASE_DIR / ".env"), env_file_encoding = "utf-8",extra = "ignore")

    
    def get_llm_model_chain(self) -> list[str]:
        fallbacks = [m.strip() for m in self.llm_fallback_models.split(",") if m.strip()]
        seen: list[str] = []

        for m in [self.llm_model.strip(), *fallbacks]:
            if m and m not in seen:
                seen.append(m)
        
        return seen


@lru_cache
def get_settings() -> Settings:
    return Settings()


def normalize_city(city: str | None) -> str:
    if not city:
        return "Bengaluru"
    
    return CANONICAL_CITIES.get(city.strip().lower(), city.strip())


def get_city_coords(city: str | None) -> tuple[float, float]:
    key = normalize_city(city).lower()
    return CITY_CENTROIDS.get(key, CITY_CENTROIDS["bengaluru"])
