from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, field_validator


class Settings(BaseSettings):
    app_env: str = "development"
    frontend_origin: str = "http://localhost:5173"
    database_url: str = ""
    simulation_catalogue_mode: bool = False
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.6-flash"
    gemini_timeout_ms: int = Field(default=25000, ge=1000, le=120000)
    gemini_retries: int = Field(default=1, ge=0, le=2)
    gemini_input_cost_per_million: float | None = Field(default=None, ge=0)
    gemini_output_cost_per_million: float | None = Field(default=None, ge=0)
    mcp_server_url: str = ""
    port: int = 8000
    genie_session_ttl_seconds: int = 1800
    genie_max_sessions: int = 500
    genie_history_turns: int = 4
    token_secret: str = ""
    token_ttl_minutes: int = 60
    mcp_allowed_hosts: list[str] = ["localhost:*", "127.0.0.1:*", "[::1]:*"]
    mcp_allowed_origins: list[str] = ["http://localhost:*", "http://127.0.0.1:*"]
    render_external_hostname: str = ""
    confirmation_ttl_seconds: int = 300
    delivery_base_rupees: int = 25
    delivery_per_km_rupees: int = 8
    delivery_speed_kmh: float = 20
    delivery_overhead_minutes: int = 5

    @field_validator("database_url", mode="before")
    @classmethod
    def use_psycopg_driver(cls, value):
        # Managed PostgreSQL providers may supply a standard PostgreSQL URL.
        if isinstance(value, str):
            for prefix in ("postgres://", "postgresql://"):
                if value.startswith(prefix):
                    return "postgresql+psycopg://" + value[len(prefix):]
        return value

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
