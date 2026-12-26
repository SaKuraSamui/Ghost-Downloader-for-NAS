"""Persistent configuration for fnOS NAS Peer Link feature pack."""
from __future__ import annotations

from typing import Any

from app.config.cfg import (
    BoolValidator,
    ConfigItem,
    OptionsConfigItem,
    OptionsValidator,
    RangeConfigItem,
    RangeValidator,
    cfg,
)
from app.models.pack import PackConfig


class FnosConfig(PackConfig):
    """Persisted in GD3 UserConfig.json under the `Fnos` section."""

    host = ConfigItem("Fnos", "Host", "")
    port = RangeConfigItem("Fnos", "Port", 14371, RangeValidator(1, 65535))
    token = ConfigItem("Fnos", "Token", "")
    autoConnect = ConfigItem("Fnos", "AutoConnect", True, BoolValidator())
    lastNasFolder = ConfigItem("Fnos", "LastNasFolder", "")
    defaultTarget = OptionsConfigItem("Fnos", "DefaultTarget", "pc", OptionsValidator(["pc", "nas"]))
    hostname = ConfigItem("Fnos", "Hostname", "")
    customPlayerPath = ConfigItem("Fnos", "CustomPlayerPath", "")
    syncPcSettings = ConfigItem("Fnos", "SyncPcSettings", True, BoolValidator())

    def setValue(self, item: ConfigItem, value: Any, *, save: bool = True) -> None:
        """Persist a single config item via GD3 global QConfig."""
        cfg.set(item, value, save=save)

    def updateConnection(
        self,
        *,
        host: str | None = None,
        port: int | None = None,
        token: str | None = None,
        hostname: str | None = None,
    ) -> None:
        """Batch-update connection fields and flush once to UserConfig.json."""
        updates: list[tuple[ConfigItem, Any]] = []
        if host is not None:
            updates.append((self.host, host.strip()))
        if port is not None:
            updates.append((self.port, int(port)))
        if token is not None:
            updates.append((self.token, token.strip()))
        if hostname is not None:
            updates.append((self.hostname, hostname.strip()))
        for idx, (item, value) in enumerate(updates):
            cfg.set(item, value, save=(idx == len(updates) - 1))
