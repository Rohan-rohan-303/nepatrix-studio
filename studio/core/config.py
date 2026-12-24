"""Load studio.toml and local .env secrets."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class ConfigError(RuntimeError):
    pass


def default_config_path() -> Path:
    env_path = os.environ.get("NEPATRIX_STUDIO_CONFIG")
    if env_path:
        return Path(env_path).expanduser()
    return Path.home() / "Nepatrix" / "studio.toml"


def _load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass
class SyncSettings:
    auto_sync_minutes: int = 10
    ingest_auto_push: bool = False
    auto_offload: dict[str, Any] = field(
        default_factory=lambda: {
            "enabled": False,
            "published_days": 14,
            "min_free_gb": 50,
        }
    )


@dataclass
class Config:
    config_path: Path
    root: Path
    data_git: str = ""
    hf_media: str = ""
    sync: SyncSettings = field(default_factory=SyncSettings)
    budget: dict[str, Any] = field(default_factory=dict)
    providers: dict[str, Any] = field(default_factory=dict)
    assembly: dict[str, Any] = field(default_factory=dict)
    github_token: str | None = field(default=None, repr=False)
    hf_token: str | None = field(default=None, repr=False)

    @property
    def data_dir(self) -> Path:
        return self.root / "data"

    @property
    def media_dir(self) -> Path:
        return self.root / "media"

    @property
    def cache_dir(self) -> Path:
        return self.root / "cache"

    @property
    def projects_dir(self) -> Path:
        return self.root / "projects"

    @property
    def exports_dir(self) -> Path:
        return self.root / "exports"

    @property
    def studio_dir(self) -> Path:
        return self.root / ".studio"

    @property
    def dry_run(self) -> bool:
        return os.environ.get("RUN_MODE", "").lower() == "dry_run"

    @classmethod
    def load(cls, config_path: Path | str | None = None) -> "Config":
        path = Path(config_path).expanduser() if config_path else default_config_path()
        path = path.resolve()
        if not path.is_file():
            raise ConfigError(f"Config file not found: {path}")
        try:
            with open(path, "rb") as fh:
                raw = tomllib.load(fh)
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise ConfigError(f"Could not read config {path}: {exc}") from exc

        raw_root = raw.get("paths", {}).get("root", "~/Nepatrix")
        root = Path(str(raw_root)).expanduser()
        if not root.is_absolute():
            root = (path.parent / root).resolve()
        else:
            root = root.resolve()

        _load_dotenv(root / ".env")

        repos = raw.get("repos", {})
        sync_raw = raw.get("sync", {})
        auto_offload = dict(sync_raw.get("auto_offload", {}) or {})
        sync = SyncSettings(
            auto_sync_minutes=int(sync_raw.get("auto_sync_minutes", 10)),
            ingest_auto_push=bool(sync_raw.get("ingest_auto_push", False)),
            auto_offload={
                "enabled": bool(auto_offload.get("enabled", False)),
                "published_days": int(auto_offload.get("published_days", 14)),
                "min_free_gb": int(auto_offload.get("min_free_gb", 50)),
            },
        )

        return cls(
            config_path=path,
            root=root,
            data_git=str(repos.get("data_git", "")),
            hf_media=str(repos.get("hf_media", "")),
            sync=sync,
            budget=dict(raw.get("budget", {}) or {}),
            providers=dict(raw.get("providers", {}) or {}),
            assembly=dict(raw.get("assembly", {}) or {}),
            github_token=os.environ.get("GITHUB_TOKEN"),
            hf_token=os.environ.get("HF_TOKEN"),
        )
