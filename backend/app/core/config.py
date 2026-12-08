import os
from typing import Literal
from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    PROJECT_NAME: str = "Global City AI Governance RAG & MCP Hub (Vertex AI Search)"
    VERSION: str = "2.0.0"
    ENVIRONMENT: str = os.getenv("ENVIRONMENT", "development")

    # GCP Settings
    GCP_PROJECT_ID: str = os.getenv("GCP_PROJECT_ID", "tdf-ocf")
    GCP_REGION: str = os.getenv("GCP_REGION", "asia-east1")

    # Vertex AI Search & Agent Builder Settings
    VERTEX_DATA_STORE_ID: str = os.getenv("VERTEX_DATA_STORE_ID", "city-governance-datastore")
    VERTEX_LOCATION: str = os.getenv("VERTEX_LOCATION", "global")
    GCS_BUCKET_NAME: str = os.getenv("GCS_BUCKET_NAME", "tdf-ocf-city-governance-docs")

    # LLM Settings
    GEMINI_CHAT_MODEL: str = Field("gemini-3.7-flash", validation_alias=AliasChoices("GEMINI_CHAT_MODEL", "GEMINI_MODEL"))
    GEMINI_CLEANER_MODEL: str = "gemini-3.5-flash-lite"
    GEMINI_LOCATION: str = "global"
    GEMINI_PROVIDER: Literal["vertex", "developer"] = "vertex"
    GEMINI_API_KEY: str = Field("", repr=False)
    GEMINI_MAX_OUTPUT_TOKENS: int = 12000
    GEMINI_TEMPERATURE: float = 1.0
    GEMINI_THINKING_BUDGET: int | None = None
    GEMINI_THINKING_LEVEL: str | None = None
    RAG_BRIEF_MAX_OUTPUT_TOKENS: int = Field(3072, ge=512, le=8192)
    RAG_THINKING_LEVEL: Literal['LOW', 'MEDIUM', 'HIGH'] = 'LOW'
    RAG_DETAILED_THINKING_LEVEL: Literal['LOW', 'MEDIUM', 'HIGH'] = 'MEDIUM'
    RAG_PREVIEW_TIMEOUT_MS: int = Field(8000, ge=1000, le=30000)
    GEMINI_TIMEOUT_MS: int = 120000
    # Legacy names: these budgets are measured in UTF-8 bytes, not model tokens.
    CONTEXT_INPUT_TOKENS: int = 36000
    CONTEXT_HISTORY_TOKENS: int = 3000
    CONTEXT_EVIDENCE_TOKENS: int = 24000
    GOOGLE_OAUTH_CLIENT_ID: str = ""
    LOGIN_ALLOWED_EMAILS: list[str] = []
    REGISTRATION_OPEN: bool = True
    AUTH_SESSION_SECRET: str = Field("", repr=False)
    AUTH_SESSION_SECONDS: int = 14400
    ACCOUNT_MAX_IDLE_DAYS: int = Field(90, ge=1, le=365)
    AUTH_FAILURE_WINDOW_SECONDS: int = Field(300, ge=60, le=3600)
    AUTH_FAILURE_ALERT_THRESHOLD: int = Field(10, ge=2, le=1000)
    AUDIT_RETENTION_DAYS: int = Field(365, ge=60, le=3650)
    AUDIT_ARCHIVE_BUCKET: str = ''
    TRANSLATION_DIAGNOSTIC_RETENTION_DAYS: int = Field(30, ge=7, le=3650)
    ADMIN_EMAILS: list[str] = []
    EDITOR_EMAILS: list[str] = []
    ALLOWED_ORIGINS: list[str] = ["http://localhost:5173", "http://localhost:8080"]
    DATABASE_URL: str = Field("sqlite:///./data/governance.db", repr=False)
    ARTIFACT_STORAGE_DIR: str = "./data/artifacts"
    ARTIFACT_GCS_BUCKET: str = ""
    ARTIFACT_TTL_HOURS: int = 24
    JOBS_PER_USER_HOUR: int = 10
    JOB_MAX_INPUT_CHARS: int = 100000
    # Local workers remain available; Gemini handles requested chunks synchronously.
    TRANSLATION_MODEL: str = 'google/translategemma-4b-it'
    TRANSLATION_RUNTIME: Literal['transformers', 'ollama', 'gemini'] = 'transformers'
    TRANSLATION_REQUESTS_PER_USER_HOUR: int = Field(120, ge=1)
    TRANSLATION_GEMINI_TIMEOUT_MS: int = Field(60000, ge=1000, le=120000)
    TRANSLATION_MODEL_REVISION: str = 'main'
    TRANSLATION_RULES_VERSION: str = 'chunk-translation-v1'
    TRANSLATION_VERIFICATION_ENABLED: bool = False
    TRANSLATION_LANGUAGES: list[str] = ['zh-TW', 'en', 'ja', 'fr', 'es', 'ru']
    TRANSLATION_MAX_ATTEMPTS: int = Field(3, ge=1, le=10)
    TRANSLATION_LEASE_SECONDS: int = Field(300, ge=60)
    TRANSLATION_INPUT_TOKENS: int = Field(1800, ge=256, le=2048)
    TRANSLATION_OUTPUT_TOKENS: int = Field(2048, ge=256, le=4096)
    WORKER_ENABLED: bool = True
    CLOUD_TASKS_QUEUE: str = ""
    WORKER_SERVICE_ACCOUNT: str = ""
    APP_ORIGIN: str = "http://localhost:8080"
    WORKER_LEGACY_ORIGINS: list[str] = []
    CHUNK_INDEX_ENABLED: bool = False
    CHUNK_DATA_STORE_ID: str = ""
    CHUNK_SEARCH_ENGINE_ID: str = ""
    DOCLING_SERVICE_URL: str = ""
    DOCLING_PYTHON: str = ""
    DOCLING_CHUNK_TOKENS: int = Field(768, ge=128, le=2048)
    DOCLING_TASKS_QUEUE: str = ''
    DOCLING_RUN_JOB: str = ''
    DOCLING_PARSE_TIMEOUT_SECONDS: int = Field(5400,ge=1)
    DOCLING_CALL_TIMEOUT_SECONDS: int = Field(5460,ge=1)
    SOFFICE_BIN: str = "soffice"
    FONT_DIR: str = "/usr/share/fonts/truetype/governance"


    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
