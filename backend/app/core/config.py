"""
Application settings.

The single source of every environment-dependent value and tunable threshold. Values are
read from the environment and `.env` with the `VERANO_` prefix; `OLLAMA_BASE_URL` is also
accepted unprefixed because it is the name the Ollama ecosystem already uses. Every field
is mirrored, with its default and a one-line description, in the repository's
`.env.example`. Everything else imports settings through `get_settings()`, which caches
one instance per process; tests build their own `Settings` and inject it.
With VERANO_ENVIRONMENT=production, settings that only make sense for local development
(a non-Secure refresh cookie, the mock provider) are refused at startup.
Master keys come from VERANO_MASTER_KEYS or the file VERANO_MASTER_KEYS_FILE (one of them),
read through `master_key_list()`.
"""

import re
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import AliasChoices, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

APP_DIR = Path(__file__).resolve().parent.parent
PRODUCTION = "production"
MASTER_KEY_SEPARATORS = re.compile(r"[,\r\n]+")
MASTER_KEYS_TWO_SOURCES = "Set VERANO_MASTER_KEYS or VERANO_MASTER_KEYS_FILE, not both."
MASTER_KEYS_FILE_UNREADABLE = "VERANO_MASTER_KEYS_FILE points to {path}, which can't be read."


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="VERANO_", extra="ignore")

    app_name: str = "Verano"
    environment: str = "development"
    api_prefix: str = "/api/v1"
    cors_origins: list[str] = []
    log_level: str = "INFO"
    log_redact_patterns: list[str] = [
        r"sk-[A-Za-z0-9_\-]{8,}",
        r"AIza[0-9A-Za-z_\-]{20,}",
        r"gsk_[A-Za-z0-9]{8,}",
        r"(?i)bearer\s+[A-Za-z0-9._\-]{8,}",
    ]

    database_url: str = "postgresql+asyncpg://verano:verano@localhost:5432/verano"
    db_pool_size: int = 10
    db_max_overflow: int = 20
    valkey_url: str = "redis://localhost:6379/0"

    master_keys: SecretStr = SecretStr("")
    master_keys_file: Path | None = None
    jwt_secret: SecretStr = SecretStr("")
    jwt_algorithm: str = "HS256"
    access_token_ttl_s: int = 900
    refresh_token_ttl_s: int = 60 * 60 * 24 * 30
    refresh_cookie_name: str = "verano_refresh"
    refresh_cookie_secure: bool = True
    password_min_length: int = 10
    allow_signup: bool = True
    auth_rate_window_s: int = 60
    auth_rate_limit_per_ip: int = 20
    auth_rate_limit_per_email: int = 5
    auth_refresh_rate_limit_per_ip: int = 600
    trusted_proxies: list[str] = []
    personal_org_name_template: str = "{name}'s workspace"
    cli_auth_request_ttl_s: int = 600
    cli_auth_poll_interval_s: int = 3

    pagination_default_limit: int = 50
    pagination_max_limit: int = 200

    ollama_base_url: str = Field(
        default="http://host.docker.internal:11434",
        validation_alias=AliasChoices("OLLAMA_BASE_URL", "VERANO_OLLAMA_BASE_URL"),
    )
    mock_provider_enabled: bool = False
    mock_models_path: Path = APP_DIR / "modules/gateway/config/mock_models.yaml"
    mock_scripted_dir: Path = APP_DIR / "modules/gateway/config/mock_scripted"
    mock_answer_key_path: Path = APP_DIR / "modules/gateway/config/mock_answer_key.yaml"

    providers_path: Path = APP_DIR / "modules/registry/config/providers.yaml"
    model_overrides_path: Path = APP_DIR / "modules/registry/config/model_overrides.yaml"
    provider_http_timeout_s: float = 15.0

    llm_timeout_s: float = 60.0
    # long writing and grouping calls (Improve), which a reasoning model may need minutes for
    assistant_timeout_s: float = 240.0
    llm_max_attempts: int = 3
    llm_backoff_base_s: float = 0.5
    llm_backoff_max_s: float = 30.0
    json_repair_attempts: int = 1
    # only an abuse ceiling: the real limit is the model's context window, checked per model by the planner
    prompt_template_max_chars: int = 2_000_000

    storage_backend: str = "local"
    storage_root: Path = APP_DIR.parent / "data"
    upload_max_bytes: int = 100_000_000
    upload_max_rows: int = 200_000
    file_parse_timeout_s: float = 300.0
    job_hard_limit_grace_s: float = 30.0
    csv_field_max_chars: int = 1_000_000
    zip_max_uncompressed_bytes: int = 1_000_000_000
    zip_max_entries: int = 10_000
    zip_max_ratio: float = 200.0
    document_max_pages: int = 500
    document_section_max_chars: int = 3_000
    profile_sample_rows: int = 20
    attachment_max_chars: int = 200_000
    attachment_max_distinct: int = 100_000
    attachment_example_values: int = 10
    report_max_listed_rows: int = 100
    import_batch_size: int = 1_000
    progress_every_rows: int = 2_000
    progress_ttl_s: int = 86_400
    sse_keepalive_s: float = 15.0
    dataset_default_category: str = "happy_path"
    dataset_default_name: str = "Test cases"
    dataset_holdout_ratio: float = 0.2
    dataset_validate_ratio: float = 0.2
    dataset_two_split_holdout_ratio: float = 0.3
    generator_default_size: int = 50
    generator_confirm_cost: Decimal = Decimal("0.25")
    generator_batch_size: int = 10
    generator_example_rows: int = 5
    generator_task_spec_rows: int = 10
    generator_max_sections: int = 8
    generator_section_chars: int = 1_500
    generator_answer_batch_size: int = 20
    generator_top_up_rounds: int = 2
    generator_timeout_s: float = 3_600.0
    embedder: str = "fastembed"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_cache_dir: Path = APP_DIR.parent / "data" / "models"
    dedupe_similarity: float = 0.92
    engine_chunk_size: int = 50
    engine_provider_concurrency: int = 8
    litellm_use_builtin_prices: bool = True
    fit_abuse_ceiling_tokens: int = 4_000_000
    cache_share_advice_threshold: float = 0.5
    max_tokens_suggestion_margin: float = 1.25
    engine_reservation_default_output_tokens: int = 4096
    engine_ambiguous_hold_s: int = 900
    answer_cache_enabled: bool = True
    engine_chunk_timeout_s: float = 1_800.0
    judge_concurrency: int = 24
    evaluation_timeout_s: float = 3_600.0
    document_max_chars: int = 5_000_000
    token_estimate_chars_per_token: int = 4

    # Phase 6: labels, agreement, judge cache, stored answers, code checks
    disabled_features: list[str] = []
    label_min_for_agreement: int = 20
    agreement_min_raw: float = 0.8
    agreement_min_kappa: float = 0.6
    # Early stopping (ADR 0042): never decide below these, at this confidence
    stopping_min_runs: int = 2
    stopping_min_cases: int = 20
    stopping_confidence: float = 0.95
    stored_answer_max_chars: int = 200_000
    judge_cache_enabled: bool = True
    judge_cache_recent_size: int = 2_048
    sandbox_url: str | None = None
    sandbox_wall_s: float = 5.0
    sandbox_cpu_s: int = 3
    sandbox_memory_mb: int = 256
    sandbox_output_chars: int = 2_000
    # Phase 7: apps under test
    app_allowed_hosts: list[str] = []
    app_timeout_s: float = 60.0
    app_concurrency: int = 5
    app_retry_attempts: int = 0
    app_response_max_bytes: int = 2_000_000
    app_max_redirects: int = 3
    conversation_max_turns: int = 8

    rate_limit_decrease_factor: float = 0.5
    rate_limit_increase_fraction: float = 0.05
    rate_limit_floor_fraction: float = 0.05
    rate_limit_acquire_timeout_s: float = 120.0
    rate_limit_state_ttl_s: int = 3600

    # Judging upgrades (ADR 0038): review queue, the judge reading the prompt, generated criteria with a
    # self-check, the combined judge call and golden answers as the judge's reference
    review_queue_max_assign: int = 500
    review_queue_page_size: int = 50
    judge_sees_prompt: bool = True
    judge_prompt_max_chars: int = 6_000
    judge_uses_reference: bool = True
    scoring_mode: Literal["accurate", "fast"] = "accurate"
    combined_judge_enabled: bool = True
    combined_judge_min_checks: int = 2
    combined_judge_max_checks: int = 8
    fast_skip_judges_after_required_failure: bool = False
    rubric_criteria_min: int = 3
    rubric_criteria_max: int = 7
    rubric_max_criterion_chars: int = 400
    # Run parameters and conversation cases (ADR 0039)
    param_sets_max: int = 6
    conversation_cases_max: int = 20
    conversation_cases_default: int = 8
    # Phase 8 (shipit): prompt labels, serving prompts to apps
    prompt_labels_max: int = 20
    prompt_label_history_depth: int = 200
    # Phase 8: traffic, online scoring and alerts (ADR 0031, ADR 0032)
    traffic_field_max_chars: int = 20_000
    traffic_meta_max_chars: int = 8_000
    traffic_import_max_bytes: int = 50_000_000
    traffic_import_max_records: int = 20_000
    traffic_problem_limit: int = 50
    traffic_receiver_max_bytes: int = 4_000_000
    traffic_receiver_max_spans: int = 2_000
    traffic_spans_per_minute: int = 60_000
    traffic_retention_days: int = 30
    traffic_scrub_pii: bool = True
    dataset_import_scrub_pii: bool = False
    traffic_long_ms: int = 10_000
    traffic_low_rating: float = 0.4
    traffic_cases_max_select: int = 300
    traffic_rule_sample_rate: float = 1.0
    traffic_judge_sample_rate: float = 0.05
    traffic_judge_monthly_limit: int = 500
    traffic_score_batch: int = 200
    traffic_process_interval_s: int = 60
    traffic_sweep_interval_s: float = 300.0
    traffic_alert_timeout_s: float = 10.0
    traffic_smtp_host: str | None = None
    traffic_smtp_port: int = 587
    traffic_smtp_user: str | None = None
    traffic_smtp_password: str | None = None
    traffic_smtp_from: str | None = None
    traffic_smtp_starttls: bool = True
    # Phase 8 (teams): invites, email, sign-in with an identity provider, audit log
    public_url: str = "http://localhost:8080"
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: SecretStr = SecretStr("")
    smtp_starttls: bool = True
    smtp_from: str = "Verano <no-reply@verano.local>"
    smtp_timeout_s: float = 10.0
    invite_ttl_days: int = 7
    email_verification_ttl_hours: int = 48
    max_open_invites: int = 100
    # JSON list of sign-in providers, each: {"name", "kind": "google"|"microsoft"|"oidc", "display_name", "client_id",
    # "client_secret", "issuer" (generic OIDC; Microsoft: the tenant id), "scopes", "organization_id" (the workspace
    # people join on first sign-in), "default_role", "roles_claim", "role_map", "allowed_domains"}
    oidc_providers: list[dict[str, Any]] = []
    oidc_state_ttl_s: int = 600
    oidc_http_timeout_s: float = 10.0
    audit_export_max_rows: int = 100_000
    # Phase 9: security pack, deeper Improve, spend control and hardening (ADRs 0035 to 0037)
    security_default_per_category: int = 10
    security_max_per_category: int = 36
    improve_rounds: int = 3
    improve_max_rounds: int = 6
    analysis_metric: str = "quality"
    analysis_aggregation: str = "mean_paired_difference"
    analysis_min_effect: float = 0.03
    analysis_alpha: float = 0.05
    analysis_power: float = 0.8
    analysis_assumed_spread: float = 0.25
    analysis_min_cases: int = 10
    test_set_reuse_warning_after: int = 3
    verdict_acceptable_labels: list[str] = ["proven_better"]
    improve_population: int = 4
    improve_quick_check: bool = True
    improve_survivors: int = 2
    improve_target_effect: float = 0.1
    improve_quick_min_cases: int = 8
    improve_quick_max_cases: int = 40
    cluster_max_clusters: int = 24
    cluster_similarity: float = 0.6
    cluster_batch_size: int = 200
    cluster_examples_per_cluster: int = 5
    engine_pause_at_cap: bool = True
    lease_seconds: float = 300.0
    lease_sweep_interval_s: float = 60.0
    breaker_failure_threshold: int = 5
    breaker_open_seconds: float = 30.0
    sse_poll_s: float = 1.0
    sse_idle_poll_s: float = 3.0
    build_commit: str | None = None
    bundle_max_bytes: int = 200_000_000
    metrics_enabled: bool = True
    metrics_path: str = "/metrics"
    metrics_latency_buckets_s: list[float] = [0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0]
    metrics_first_result_ttl_s: int = 86_400
    valkey_retry_attempts: int = 3
    otel_traces_endpoint: str | None = None
    otel_service_name: str = "verano"

    @model_validator(mode="after")
    def _production_is_locked_down(self) -> "Settings":
        if self.environment != PRODUCTION:
            return self
        if not self.refresh_cookie_secure:
            raise ValueError("VERANO_REFRESH_COOKIE_SECURE must be true when VERANO_ENVIRONMENT=production")
        if self.mock_provider_enabled:
            raise ValueError("VERANO_MOCK_PROVIDER_ENABLED must be false when VERANO_ENVIRONMENT=production")
        return self

    @model_validator(mode="after")
    def _one_source_of_master_keys(self) -> "Settings":
        if self.master_keys_file is not None and self.master_keys.get_secret_value().strip():
            raise ValueError(MASTER_KEYS_TWO_SOURCES)
        return self

    def master_key_list(self) -> list[str]:
        if self.master_keys_file is None:
            raw = self.master_keys.get_secret_value()
        else:
            try:
                raw = self.master_keys_file.read_text(encoding="utf-8")
            except OSError as error:
                raise ValueError(MASTER_KEYS_FILE_UNREADABLE.format(path=self.master_keys_file)) from error
        return [key.strip() for key in MASTER_KEY_SEPARATORS.split(raw) if key.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
