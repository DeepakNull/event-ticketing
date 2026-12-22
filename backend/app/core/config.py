from functools import lru_cache 
from pydantic_settings import BaseSettings, SettingsConfigDict 


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extras="ignore")
    
    env: str = "development"
    log_level: str = "INFO"
    database_url: str
    test_database_url: str | None = None
    redis_url: str
    test_redis_url: str | None = None
    jwt_secret: str
    jwt_expire_minutes: int = 1440
    qr_secret: str
    hold_ttl_seconds: int = 600
    payment_grace_minutes: int = 5
    max_seats_per_hold: int = 6
    payment_gateway: str = "fake"
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""
    razorpay_webhook_secret: str = ""
    reconciler_interval_seconds: int = 60
    reconcile_after_seconds: int = 180
    redis_gate_enabled: bool = True
    sweeper_interval_seconds: int = 15
    run_background_jobs: bool = False
    rate_limit_enabled: bool = True
    refund_cutoff_hours: int = 24
    cors_origins: str = "http://localhost:5173"  
    
    @property 
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]
    

@lru_cache()
def get_settings() -> Settings:
    return Settings() 