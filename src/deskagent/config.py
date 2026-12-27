"""YAML + environment configuration with strict validation.

Secrets are never stored in the YAML file: each provider names an environment
variable via ``api_key_env``. ``${VAR}`` references anywhere in the YAML are
expanded from the environment (including a local ``.env`` file).
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Literal

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field, model_validator

_ENV_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")

ProviderName = Literal["openai_compat", "anthropic", "gemini", "ollama"]


class ProviderConfig(BaseModel):
    """Provider settings; omitted fields inherit that provider's built-in defaults."""

    base_url: str = ""
    api_key_env: str | None = None
    model: str = ""
    timeout_s: float = Field(default=60.0, gt=0)
    max_tokens: int = Field(default=1024, gt=0)
    extra_headers: dict[str, str] = Field(default_factory=dict)
    use_json_schema_fallback: bool = False


class ProvidersConfig(BaseModel):
    openai_compat: ProviderConfig = Field(
        default_factory=lambda: ProviderConfig(
            base_url="https://api.openai.com/v1",
            api_key_env="OPENAI_API_KEY",
            model="gpt-4o",
        )
    )
    anthropic: ProviderConfig = Field(
        default_factory=lambda: ProviderConfig(
            base_url="https://api.anthropic.com",
            api_key_env="ANTHROPIC_API_KEY",
            model="claude-sonnet-4-5",
        )
    )
    gemini: ProviderConfig = Field(
        default_factory=lambda: ProviderConfig(
            base_url="https://generativelanguage.googleapis.com/v1beta",
            api_key_env="GEMINI_API_KEY",
            model="gemini-2.5-flash",
        )
    )
    ollama: ProviderConfig = Field(
        default_factory=lambda: ProviderConfig(
            base_url="http://127.0.0.1:11434",
            api_key_env=None,
            model="llava:latest",
            timeout_s=120.0,
        )
    )


class CaptureConfig(BaseModel):
    fps: float = Field(default=2.0, gt=0, le=60)
    target: Literal["primary", "all", "window", "region"] = "primary"
    monitor_index: int = Field(default=0, ge=0)
    window_title_contains: str = ""
    region: tuple[int, int, int, int] | None = None
    scale: float = Field(default=0.5, gt=0, le=1.0)
    max_width: int = Field(default=1280, gt=0)
    format: Literal["jpeg", "webp"] = "jpeg"
    quality: int = Field(default=75, ge=1, le=95)
    diff_threshold: float = Field(default=0.015, ge=0, le=1)
    diff_changed_ratio: float = Field(default=0.02, ge=0, le=1)
    min_send_interval_ms: int = Field(default=250, ge=0)
    max_quiet_s: float = Field(default=15.0, gt=0, le=600.0)
    max_frame_history: int = Field(default=3, ge=0, le=8)

    @model_validator(mode="after")
    def _check_region(self) -> CaptureConfig:
        if self.target == "region" and self.region is None:
            raise ValueError("capture.region is required when target is 'region'")
        if self.region is not None and (self.region[2] <= 0 or self.region[3] <= 0):
            raise ValueError("capture.region width and height must be positive")
        return self


DEFAULT_SYSTEM_PROMPT = (
    "You are a desktop computer-use assistant. You receive a screenshot of the "
    "user's screen and must return a single JSON object with an 'actions' array. "
    "Coordinates use a 0-1000 normalized grid relative to the supplied screenshot "
    "(0,0 = top-left, 1000,1000 = bottom-right). Describe your intent briefly in "
    "'thinking', then choose one or more actions from the provided tool schema. "
    "Prefer the fewest actions needed. Never click password fields or "
    "authentication prompts. If the user's goal is achieved, emit a 'done' action."
)


class AgentConfig(BaseModel):
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    goal: str = ""
    max_steps: int = Field(default=60, ge=1)
    step_timeout_s: float = Field(default=60.0, gt=0)
    max_actions_per_turn: int = Field(default=4, ge=1, le=16)
    action_delay_ms: int = Field(default=60, ge=0)
    pre_action_delay_ms: int = Field(default=120, ge=0)
    post_action_settle_ms: int = Field(default=250, ge=0)
    coordinate_space: int = Field(default=1000, ge=100, le=10000)


class OverlayConfig(BaseModel):
    enabled: bool = True
    reticle_ms: int = Field(default=400, ge=0)
    status_pill: bool = True
    opacity: float = Field(default=0.9, ge=0.1, le=1.0)
    shape_ttl_ms: int = Field(default=3000, ge=0)


class SafetyConfig(BaseModel):
    esc_double_window_ms: int = Field(default=450, ge=50)
    confirm_before_action: bool = False
    confirm_patterns: list[str] = Field(default_factory=list)
    require_confirm_on_hotkeys: list[str] = Field(default_factory=list)
    blocked_apps: list[str] = Field(default_factory=list)
    allow_only_apps: list[str] = Field(default_factory=list)


class VideoConfig(BaseModel):
    """Settings for the local ffmpeg + Whisper video-editing engine."""

    ffmpeg: str = "ffmpeg"
    ffprobe: str = "ffprobe"
    whisper_model: str = "base"       # tiny | base | small | medium | large-v3
    whisper_device: str = "auto"      # auto | cpu | cuda
    whisper_compute_type: str = "int8"
    language: str | None = None
    silence_threshold_db: float = -35.0
    min_silence_s: float = 0.45
    keep_silence_s: float = 0.12
    min_clip_s: float = 0.20
    caption_max_chars: int = 60
    title_duration_s: float = 3.0
    crf: int = 20
    preset: str = "veryfast"
    output_dir: Path = Path("./output")
    editor_command: str = ""          # e.g. "CapCut.exe" or full path to a GUI editor
    retake_phrases: list[str] = Field(
        default_factory=lambda: [
            r"(?i)\b(sorry|oops|wait|hold on|let me start over|start again|redo|mistake|um+)\b"
        ]
    )


class DebugConfig(BaseModel):
    enabled: bool = False
    save_frames: bool = False
    save_trace: bool = False
    directory: Path = Path("./debug")
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    @model_validator(mode="after")
    def _check_debug_writes(self) -> DebugConfig:
        if (self.save_frames or self.save_trace) and not self.enabled:
            raise ValueError("debug.save_frames/save_trace require debug.enabled: true")
        return self


class AppConfig(BaseModel):
    provider: ProviderName = "openai_compat"
    model: str | None = None
    providers: ProvidersConfig = Field(default_factory=ProvidersConfig)
    capture: CaptureConfig = Field(default_factory=CaptureConfig)
    agent: AgentConfig = Field(default_factory=AgentConfig)
    overlay: OverlayConfig = Field(default_factory=OverlayConfig)
    safety: SafetyConfig = Field(default_factory=SafetyConfig)
    video: VideoConfig = Field(default_factory=VideoConfig)
    debug: DebugConfig = Field(default_factory=DebugConfig)
    source_path: Path | None = Field(default=None, exclude=True)

    def provider_config(self) -> ProviderConfig:
        """Resolve partial provider overrides against that provider's defaults."""
        defaults = getattr(ProvidersConfig(), self.provider)
        overrides = getattr(self.providers, self.provider).model_dump(exclude_unset=True)
        merged = {**defaults.model_dump(), **overrides}
        if self.model:
            merged["model"] = self.model
        return ProviderConfig.model_validate(merged)

    def api_key(self) -> str:
        env_name = self.provider_config().api_key_env
        if not env_name:
            return ""
        return os.environ.get(env_name, "")


def _expand_env(value: Any) -> Any:
    if isinstance(value, str):
        return _ENV_REF.sub(lambda m: os.environ.get(m.group(1), ""), value)
    if isinstance(value, list):
        return [_expand_env(item) for item in value]
    if isinstance(value, dict):
        return {key: _expand_env(item) for key, item in value.items()}
    return value


def load_config(path: str | Path | None = None, *, load_env: bool = True) -> AppConfig:
    """Load configuration from YAML, expanding ``${VAR}`` references."""
    if load_env:
        # Search from cwd upward for a .env file; never override real env vars.
        load_dotenv(find_dotenv(), override=False)
    resolved = Path(path).expanduser().resolve() if path else Path.cwd() / "config.yaml"
    if not resolved.is_file():
        raise FileNotFoundError(f"Configuration file not found: {resolved}")
    raw = yaml.safe_load(resolved.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError("Configuration root must be a YAML mapping")
    return AppConfig.model_validate(_expand_env(raw)).model_copy(
        update={"source_path": resolved}
    )


def find_dotenv(start: Path | None = None) -> Path | None:
    """Walk upwards looking for .env, stopping at the filesystem root."""
    current = (start or Path.cwd()).resolve()
    for candidate in (current, *current.parents):
        dotenv = candidate / ".env"
        if dotenv.is_file():
            return dotenv
    return None
