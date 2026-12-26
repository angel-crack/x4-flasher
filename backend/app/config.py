"""Runtime configuration, read from environment variables (and `.env` in development)."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: Literal["development", "test", "production"] = "development"

    # --- MongoDB ---
    mongo_uri: str = "mongodb://localhost:27017/?directConnection=true"
    mongo_db: str = "eink"

    # --- Authentication (people, in the web app) ---
    # "auth0": verify Auth0 access tokens (always in production).
    # "dev": trust the X-Dev-User header (local development and tests only).
    auth_mode: Literal["auth0", "dev"] = "auth0"
    auth0_domain: str = ""
    auth0_issuer: str = ""  # defaults to https://<auth0_domain>/
    auth0_audience: str = "https://eink.negentropix.app"
    # Other APIs of the same tenant whose tokens may read the reading summary
    # (GET /api/reading/summary), comma-separated: the Negentropix iPhone app.
    auth0_reading_audiences: str = "https://api.negentropix.app"
    # Public id of the "eink Web" SPA app; served to the browser by /api/config.
    auth0_client_id: str = ""
    # Custom claim added by the tenant's `add-email-claim` Action.
    auth0_email_claim: str = "https://negentropix.app/email"
    dev_user_email: str = ""
    # The Auth0 tenant is shared with Negentropix and MyLife: only these people get in.
    allowed_emails: str = ""
    allowed_subs: str = ""

    # --- Connections to the person's other apps (Negentropix, MyLife, any HTTPS API) ---
    # Where an app of apps.py lives, if not in production: {"mylife": "http://localhost:8012"}
    app_urls: dict[str, str] = {}
    # Public origin of this site: the OAuth callback is <public_url>/api/connections/callback.
    public_url: str = "http://localhost:5173"
    # "eink Connections" Regular Web Application in the same Auth0 tenant. It only
    # gets tokens for the other apps' APIs (with offline_access); sign-in stays the SPA.
    auth0_connect_client_id: str = ""
    auth0_connect_client_secret: str = ""
    # Fernet key that encrypts saved refresh tokens and API keys. Never change it
    # once connections exist (they would have to be connected again).
    token_key: str = ""
    fetch_timeout_seconds: float = 10.0
    # Production only calls public https hosts (the server shares a network with MongoDB).
    allow_private_targets: bool = False

    # --- Devices ---
    pairing_ttl_seconds: int = 600
    # How often a reader should come back for a new feed (it may sleep longer).
    default_refresh_minutes: int = 15
    default_timezone: str = "America/Bogota"

    # --- Library (EPUBs, kept in the database) ---
    library_max_mb: int = 500
    book_max_mb: int = 50

    # --- Web app ---
    # Built frontend (Vite `dist/`). Served at / when the folder exists.
    static_dir: Path = Path(__file__).resolve().parent.parent / "static"

    @property
    def allowed_email_set(self) -> set[str]:
        return {e.strip().lower() for e in self.allowed_emails.split(",") if e.strip()}

    @property
    def allowed_sub_set(self) -> set[str]:
        return {s.strip() for s in self.allowed_subs.split(",") if s.strip()}

    @property
    def allowlist_enabled(self) -> bool:
        return bool(self.allowed_email_set or self.allowed_sub_set)

    @property
    def connect_enabled(self) -> bool:
        return bool(self.auth0_domain and self.auth0_connect_client_id and self.auth0_connect_client_secret)

    @property
    def connect_callback_url(self) -> str:
        return self.public_url.rstrip("/") + "/api/connections/callback"

    @model_validator(mode="after")
    def _check(self) -> "Settings":
        if self.environment == "production" and self.auth_mode != "auth0":
            raise ValueError("AUTH_MODE must be 'auth0' in production")
        if self.environment == "production" and not self.allowlist_enabled:
            raise ValueError("ALLOWED_EMAILS or ALLOWED_SUBS is required in production")
        if self.environment == "production" and not self.token_key:
            raise ValueError("TOKEN_KEY is required in production")
        if self.auth_mode == "auth0" and not self.auth0_domain:
            raise ValueError("AUTH0_DOMAIN is required when AUTH_MODE=auth0")
        if self.auth_mode == "auth0" and not self.auth0_issuer:
            self.auth0_issuer = f"https://{self.auth0_domain}/"
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
