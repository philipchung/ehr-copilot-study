"""Runtime configuration for the study app."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import quote, urlparse

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from study_app.constants import STUDY_BLOCK_START_WEEKDAYS
from study_app.study_algorithm_defaults import (
    ASSIGNMENT_DIRECTED_DYAD_WEIGHT,
    ASSIGNMENT_LOAD_WEIGHT,
    ASSIGNMENT_RECIPROCAL_DYAD_WEIGHT,
    ASSIGNMENT_SPECIALTY_EXPOSURE_WEIGHT,
    SUBSET_ANES_A_PROPORTIONALITY_WEIGHT,
    SUBSET_SPECIALTY_BALANCE_WEIGHT,
    SUBSET_TARGET_FRACTION_WEIGHT,
)


def _default_data_dir() -> Path:
    return Path.home() / ".ehr-copilot-study" / "study_app"


DEFAULT_DATABASE_URL = "postgresql+psycopg://study_app:demo-local-only@127.0.0.1:55432/study_app"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="STUDY_APP_",
        extra="ignore",
    )

    app_name: str = "ChatEHR Preop"
    environment: str = "development"
    debug: bool = True
    allowed_origins: Annotated[tuple[str, ...], NoDecode] = (
        "http://127.0.0.1:5174",
        "http://localhost:5174",
        "http://127.0.0.1:4174",
        "http://localhost:4174",
    )

    database_url: str = DEFAULT_DATABASE_URL
    db_host: str | None = None
    db_port: int = 5432
    db_user: str | None = None
    db_password: str | None = None
    db_name: str | None = None
    frontend_dist_dir: Path = Field(
        default_factory=lambda: Path(__file__).resolve().parents[2] / "frontend" / "dist"
    )
    data_dir: Path = Field(default_factory=_default_data_dir)
    exports_dir: Path = Field(default_factory=lambda: _default_data_dir() / "exports")
    secondary_export_dir: Path | None = None
    backup_dir: Path = Field(default_factory=lambda: _default_data_dir() / "backups")
    secondary_backup_dir: Path | None = None

    session_cookie_name: str = "study_app_session"
    session_cookie_secure: bool | None = None
    session_ttl_hours: int = 12
    session_idle_minutes: int = 120
    password_salt: str = "change-me"
    public_app_base_url: str = "http://127.0.0.1:5174"
    password_reset_token_ttl_minutes: int = 60
    trusted_proxy_hops: int = 0
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from_email: str = "no-reply@example.org"
    smtp_from_name: str = "ChatEHR Preop"
    smtp_tls_mode: str = "starttls"
    rater_status_email_app_url: str = ""
    support_alert_emails: Annotated[tuple[str, ...], NoDecode] = ()
    offline_conflict_policy: str = "prompt"
    auth_rate_limit_window_minutes: int = 15
    auth_rate_limit_max_attempts: int = 5
    code_revision: str | None = None

    overdue_warning_days: int = 7
    overdue_escalation_days: int = 14
    subset_selection_fraction: float = 0.30
    subset_selection_target_fraction_weight: float = Field(
        default=SUBSET_TARGET_FRACTION_WEIGHT, ge=0.0
    )
    subset_selection_specialty_balance_weight: float = Field(
        default=SUBSET_SPECIALTY_BALANCE_WEIGHT, ge=0.0
    )
    subset_selection_anes_a_proportionality_weight: float = Field(
        default=SUBSET_ANES_A_PROPORTIONALITY_WEIGHT, ge=0.0
    )
    assignment_load_balance_weight: float = Field(default=ASSIGNMENT_LOAD_WEIGHT, ge=0.0)
    assignment_directed_dyad_weight: float = Field(default=ASSIGNMENT_DIRECTED_DYAD_WEIGHT, ge=0.0)
    assignment_reciprocal_dyad_weight: float = Field(
        default=ASSIGNMENT_RECIPROCAL_DYAD_WEIGHT, ge=0.0
    )
    assignment_specialty_exposure_weight: float = Field(
        default=ASSIGNMENT_SPECIALTY_EXPOSURE_WEIGHT, ge=0.0
    )
    block_start_weekday: str = "sunday"
    block_duration_days: int = Field(default=7, ge=1)

    worker_poll_seconds: int = 15
    api_workers: int = 1
    immediate_job_dispatch_enabled: bool = True
    default_timezone: str = "America/Los_Angeles"
    hostname: str = "study.example.org"
    fallback_hostname_1: str | None = None
    fallback_hostname_2: str | None = None
    source_final_stamping_enabled: bool = False
    frozen_source_resolution_enabled: bool = False
    rater_correction_ui_enabled: bool = False
    rater_correction_open_enabled: bool = False

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def _parse_allowed_origins(
        cls, value: str | tuple[str, ...] | list[str] | None
    ) -> tuple[str, ...] | None:
        if value is None:
            return None
        if isinstance(value, str):
            return tuple(origin.strip() for origin in value.split(",") if origin.strip())
        if isinstance(value, (list, tuple)):
            return tuple(str(origin).strip() for origin in value if str(origin).strip())
        return value

    @field_validator("smtp_tls_mode")
    @classmethod
    def _validate_smtp_tls_mode(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"starttls", "ssl", "none"}:
            raise ValueError("smtp_tls_mode must be one of: starttls, ssl, none.")
        return normalized

    @field_validator("support_alert_emails", mode="before")
    @classmethod
    def _parse_support_alert_emails(
        cls, value: str | tuple[str, ...] | list[str] | None
    ) -> tuple[str, ...] | None:
        if value is None:
            return None
        if isinstance(value, str):
            return tuple(email.strip() for email in value.split(",") if email.strip())
        if isinstance(value, (list, tuple)):
            return tuple(str(email).strip() for email in value if str(email).strip())
        return value

    @field_validator("block_start_weekday")
    @classmethod
    def _validate_block_start_weekday(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in STUDY_BLOCK_START_WEEKDAYS:
            allowed = ", ".join(STUDY_BLOCK_START_WEEKDAYS)
            raise ValueError(f"block_start_weekday must be one of: {allowed}.")
        return normalized

    @field_validator("secondary_export_dir", "secondary_backup_dir", mode="before")
    @classmethod
    def _normalize_optional_secondary_dir(cls, value: object) -> object:
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        if isinstance(value, (str, Path)):
            return Path(value).expanduser()
        return value

    @field_validator("db_host", "db_user", "db_name", mode="before")
    @classmethod
    def _normalize_optional_database_component(cls, value: object) -> object:
        if value is None:
            return None
        if isinstance(value, str):
            normalized = value.strip()
            return normalized or None
        return value

    @field_validator("frontend_dist_dir", "data_dir", "exports_dir", "backup_dir", mode="before")
    @classmethod
    def _normalize_required_paths(cls, value: object) -> object:
        if isinstance(value, (str, Path)):
            return Path(value).expanduser()
        return value

    @model_validator(mode="after")
    def _derive_runtime_paths(self) -> Settings:
        if _should_derive_database_url_from_components(self):
            self.database_url = _derive_database_url_from_components(self)
        if "exports_dir" not in self.model_fields_set:
            self.exports_dir = self.data_dir / "exports"
        if "backup_dir" not in self.model_fields_set:
            self.backup_dir = self.data_dir / "backups"
        subset_weight_total = (
            self.subset_selection_target_fraction_weight
            + self.subset_selection_specialty_balance_weight
            + self.subset_selection_anes_a_proportionality_weight
        )
        if subset_weight_total <= 0:
            raise ValueError("at least one subset selection weight must be greater than 0.")
        assignment_weight_total = (
            self.assignment_load_balance_weight
            + self.assignment_directed_dyad_weight
            + self.assignment_reciprocal_dyad_weight
            + self.assignment_specialty_exposure_weight
        )
        if assignment_weight_total <= 0:
            raise ValueError("at least one assignment scoring weight must be greater than 0.")
        return self


def _should_derive_database_url_from_components(settings: Settings) -> bool:
    return settings.db_host is not None and (
        settings.database_url.strip() == ""
        or (
            settings.database_url == DEFAULT_DATABASE_URL
            and "database_url" not in settings.model_fields_set
        )
    )


def _derive_database_url_from_components(settings: Settings) -> str:
    missing = [
        name
        for name, value in (
            ("db_user", settings.db_user),
            ("db_password", settings.db_password),
            ("db_name", settings.db_name),
        )
        if value is None or value == ""
    ]
    if missing:
        joined = ", ".join(missing)
        raise ValueError(f"{joined} must be configured when db_host is set.")

    host = settings.db_host or ""
    host_for_url = f"[{host}]" if ":" in host and not host.startswith("[") else host
    return (
        "postgresql+psycopg://"
        f"{quote(settings.db_user or '', safe='')}:"
        f"{quote(settings.db_password or '', safe='')}"
        f"@{host_for_url}:{settings.db_port}/"
        f"{quote(settings.db_name or '', safe='')}"
    )


def _validate_database_url(database_url: str) -> None:
    if not database_url.startswith("postgresql"):
        raise ValueError("study_app supports only PostgreSQL database URLs.")


def session_cookie_secure(settings: Settings) -> bool:
    if settings.session_cookie_secure is not None:
        return settings.session_cookie_secure
    return settings.environment not in {"development", "test"}


def trusted_hosts(settings: Settings) -> tuple[str, ...]:
    hosts = [settings.hostname.strip(), "localhost", "127.0.0.1"]
    for hostname in (settings.fallback_hostname_1, settings.fallback_hostname_2):
        if hostname is None:
            continue
        hosts.append(hostname.strip())
    normalized: list[str] = []
    for host in hosts:
        if not host or host in normalized:
            continue
        normalized.append(host)
    return tuple(normalized)


def _validate_security_settings(settings: Settings) -> None:
    if settings.trusted_proxy_hops < 0:
        raise ValueError("trusted_proxy_hops must be greater than or equal to 0.")
    parsed_public_app_base_url = urlparse(settings.public_app_base_url)
    if (
        parsed_public_app_base_url.scheme not in {"http", "https"}
        or not parsed_public_app_base_url.netloc
    ):
        raise ValueError("public_app_base_url must be a valid absolute http or https URL.")
    if any(origin == "*" for origin in settings.allowed_origins):
        raise ValueError("CORS allowed_origins must be explicit and cannot contain '*'.")
    if settings.environment not in {"development", "test"}:
        if settings.debug:
            raise ValueError("debug must be disabled outside development and test.")
        if settings.password_salt == "change-me":
            raise ValueError("password_salt must be configured outside development and test.")
        if not settings.allowed_origins:
            raise ValueError("allowed_origins must be configured outside development and test.")
        if not session_cookie_secure(settings):
            raise ValueError(
                "session_cookie_secure must resolve to true outside development and test."
            )
        if not settings.smtp_host:
            raise ValueError("smtp_host must be configured outside development and test.")
        if parsed_public_app_base_url.hostname in {"127.0.0.1", "localhost"}:
            raise ValueError(
                "public_app_base_url must be configured to a non-localhost host "
                "outside development and test."
            )


def validate_settings(settings: Settings) -> Settings:
    _validate_database_url(settings.database_url)
    _validate_security_settings(settings)
    return settings


def prepare_settings(settings: Settings) -> Settings:
    validate_settings(settings)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.exports_dir.mkdir(parents=True, exist_ok=True)
    settings.backup_dir.mkdir(parents=True, exist_ok=True)
    return settings


def build_settings(
    *,
    load_env_file: bool = False,
    load_env_vars: bool = True,
    env_file: str | Path | None = None,
    prepare_runtime: bool = True,
    **overrides: Any,
) -> Settings:
    resolved_env_file = (
        str(env_file)
        if load_env_file and env_file is not None
        else ".env"
        if load_env_file
        else None
    )
    settings_kwargs: dict[str, Any] = {"_env_file": resolved_env_file, **overrides}
    if _has_nonblank_database_url_override(overrides):
        settings_kwargs["db_host"] = None
    if not load_env_vars:
        settings_kwargs["_env_prefix"] = "__STUDY_APP_DISABLED_ENV_PREFIX__"
    settings = Settings(**settings_kwargs)
    return prepare_settings(settings) if prepare_runtime else validate_settings(settings)


def _has_nonblank_database_url_override(overrides: dict[str, Any]) -> bool:
    database_url = overrides.get("database_url")
    return isinstance(database_url, str) and bool(database_url.strip())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return build_settings(load_env_file=True)
