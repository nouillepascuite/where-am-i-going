from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    google_client_id: str
    google_client_secret: str
    app_base_url: str = "http://localhost:8000"
    anthropic_api_key: str
    mapbox_token: str | None = None


settings = Settings()
