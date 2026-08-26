from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_BASE_URL = "https://estadistapi.inei.gob.pe/api/v1"

#: Census 2017 is a closed dataset and the 25 departments are fixed by law, so
#: /cpv/ and /ubigeo/ payloads are cached for 30 days. Indicator/thematic trees
#: can be re-published, so they get 6 hours.
DEFAULT_TTL_CENSUS = 60 * 60 * 24 * 30
DEFAULT_TTL_INDICATORS = 60 * 60 * 6


class INEISettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    base_url: str = Field(default=DEFAULT_BASE_URL, alias="INEI_BASE_URL")
    cache_ttl: int = Field(default=DEFAULT_TTL_INDICATORS, alias="INEI_CACHE_TTL", ge=0)
    cache_ttl_census: int = Field(
        default=DEFAULT_TTL_CENSUS, alias="INEI_CACHE_TTL_CENSUS", ge=0
    )
    timeout: float = Field(default=30.0, alias="INEI_TIMEOUT", gt=0)
    max_retries: int = Field(default=2, alias="INEI_MAX_RETRIES", ge=0, le=5)
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")


_settings: INEISettings | None = None


def get_settings() -> INEISettings:
    global _settings
    if _settings is None:
        _settings = INEISettings()
    return _settings
