from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "hackathon-backend"
    app_env: str = "development"
    log_level: str = "INFO"

    # AWS — use REGION (not AWS_REGION, which is reserved by Lambda)
    region: str = "ap-south-1"
    bedrock_model_id: str = "anthropic.claude-3-5-sonnet-20241022-v2:0"

    # Anthropic API fallback
    anthropic_api_key: str | None = None

    # Storage
    s3_bucket: str | None = None
    dynamo_table: str | None = None

    # CORS — comma-separated
    cors_origins: str = "http://localhost:3000"

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
