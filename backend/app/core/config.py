from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration loaded from environment variables."""

    environment: str = "dev"
    app_name: str = "MarketFlow"
    database_url: str = "postgresql+psycopg://marketflow:marketflow_dev_pw@postgres:5432/marketflow"
    redis_url: str = "redis://redis:6379/0"

    jwt_secret_key: str = "dev-only-change-in-production"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 480

    storage_backend: str = "local"
    local_storage_path: str = "/app/storage"
    s3_bucket_name: str = ""
    aws_region: str = "us-east-1"
    sftp_username: str = ""
    sftp_password: str = ""
    sftp_private_key: str = ""
    sftp_port: int = 22
    notification_webhook_url: str = ""
    sendgrid_api_key: str = ""
    sendgrid_sender_email: str = ""
    pii_encryption_key: str = "dev-only-pii-key-change-in-production"
    slow_run_threshold_minutes: int = 30
    retention_days: int = 90

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
