"""Shared application state and dependencies for the API."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Callable

from fastapi import Request

from ..core.config import Config
from ..sync.hf import HFClient
from .events import EventBroker

HFClientFactory = Callable[[Config], Any]


class AppState:
    """Lazy per-app configuration, event broker, and HF client factory."""

    def __init__(
        self,
        config: Config | str | Path | None = None,
        hf_factory: HFClientFactory | None = None,
    ) -> None:
        self._config: Config | None = config if isinstance(config, Config) else None
        self._config_path: Path | None = (
            Path(config) if isinstance(config, (str, Path)) else None
        )
        self._hf_factory = hf_factory
        self._config_lock = threading.Lock()
        self.broker = EventBroker()

    def config(self) -> Config:
        if self._config is None:
            with self._config_lock:
                if self._config is None:
                    self._config = Config.load(self._config_path)
        return self._config

    def hf(self) -> Any:
        config = self.config()
        if self._hf_factory is not None:
            return self._hf_factory(config)
        return HFClient(config.hf_media, config.hf_token, config.cache_dir)


def get_state(request: Request) -> AppState:
    return request.app.state.studio_state
