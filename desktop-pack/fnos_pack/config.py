"""Persistent configuration and multi-server profile model for fnOS NAS Peer Link."""
from __future__ import annotations

import ipaddress
import json
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from app.config.cfg import (
    BoolValidator,
    ConfigItem,
    RangeConfigItem,
    RangeValidator,
    cfg,
)
from app.models.pack import PackConfig


@dataclass(frozen=True)
class Endpoint:
    """Normalized HTTP/WS endpoint supporting http/https, IPv4/IPv6, custom ports, and basePath."""

    scheme: str
    host: str
    port: int
    basePath: str = ""

    @classmethod
    def parse(cls, raw: str, *, defaultPort: int = 14371) -> Endpoint:
        cleaned = str(raw or "").strip()
        if not cleaned:
            return cls(scheme="http", host="", port=int(defaultPort), basePath="")

        hasScheme = "://" in cleaned
        toParse = cleaned if hasScheme else f"http://{cleaned}"
        parsed = urlsplit(toParse)

        scheme = (parsed.scheme or "http").lower()
        if scheme == "wss":
            scheme = "https"
        elif scheme == "ws" or scheme not in {"http", "https"}:
            scheme = "http"

        host = (parsed.hostname or "").strip()
        if parsed.port is not None:
            port = int(parsed.port)
        elif hasScheme:
            port = 443 if scheme == "https" else 80
        else:
            port = int(defaultPort)

        path = (parsed.path or "").strip()
        if path in {"", "/"}:
            basePath = ""
        else:
            basePath = "/" + path.strip("/")

        return cls(scheme=scheme, host=host, port=port, basePath=basePath)

    @classmethod
    def fromHostPort(cls, host: str, port: int = 14371) -> Endpoint:
        cleaned = str(host or "").strip()
        if "://" in cleaned:
            return cls.parse(cleaned, defaultPort=port)
        if not cleaned:
            return cls(scheme="http", host="", port=int(port or 14371), basePath="")
        bare = cleaned.strip("[]")
        return cls(scheme="http", host=bare, port=int(port or 14371), basePath="")

    @property
    def isValid(self) -> bool:
        return bool(self.host) and 1 <= self.port <= 65535

    @property
    def isTls(self) -> bool:
        return self.scheme == "https"

    @property
    def wsScheme(self) -> str:
        return "wss" if self.isTls else "ws"

    @property
    def isIpv6(self) -> bool:
        return ":" in self.host

    @property
    def hostLiteral(self) -> str:
        return f"[{self.host}]" if self.isIpv6 else self.host

    @property
    def isDefaultPort(self) -> bool:
        return (self.isTls and self.port == 443) or (not self.isTls and self.port == 80)

    @property
    def hostHeader(self) -> str:
        return self.hostLiteral if self.isDefaultPort else f"{self.hostLiteral}:{self.port}"

    @property
    def baseUrl(self) -> str:
        if not self.host:
            return ""
        return f"{self.scheme}://{self.hostHeader}{self.basePath}"

    @property
    def isPrivateHost(self) -> bool:
        if not self.host:
            return False
        try:
            addr = ipaddress.ip_address(self.host)
            return bool(addr.is_private or addr.is_loopback or addr.is_link_local)
        except ValueError:
            lower = self.host.lower()
            return lower == "localhost" or lower.endswith((".local", ".lan", ".ts.net"))

    def httpPath(self, relPath: str) -> str:
        rel = "/" + str(relPath or "").lstrip("/")
        return f"{self.basePath}{rel}" if self.basePath else rel

    def httpUrl(self, relPath: str) -> str:
        if not self.host:
            return ""
        rel = "/" + str(relPath or "").lstrip("/")
        return f"{self.baseUrl}{rel}"


@dataclass
class ServerProfile:
    """Single NAS server connection & sync profile."""

    id: str
    name: str = ""
    url: str = ""
    token: str = ""
    platform: str = "fnos"
    serverId: str = ""
    autoConnect: bool = True
    syncPcSettings: bool = True
    lastFolder: str = ""
    allowInsecureTls: bool = False
    socks5Proxy: str = ""

    @property
    def displayName(self) -> str:
        if self.name.strip():
            return self.name.strip()
        ep = Endpoint.parse(self.url)
        return ep.host or "NAS"

    def toDict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "url": self.url,
            "token": self.token,
            "platform": self.platform,
            "serverId": self.serverId,
            "autoConnect": bool(self.autoConnect),
            "syncPcSettings": bool(self.syncPcSettings),
            "lastFolder": self.lastFolder,
            "allowInsecureTls": bool(self.allowInsecureTls),
            "socks5Proxy": self.socks5Proxy,
        }

    @classmethod
    def fromDict(cls, data: dict[str, Any]) -> ServerProfile:
        pid = str(data.get("id") or "").strip() or f"srv_{uuid4().hex[:8]}"
        platform = str(data.get("platform") or "fnos").strip().lower()
        if platform not in {"fnos", "docker"}:
            platform = "fnos"
        return cls(
            id=pid,
            name=str(data.get("name") or "").strip(),
            url=str(data.get("url") or "").strip(),
            token=str(data.get("token") or "").strip(),
            platform=platform,
            serverId=str(data.get("serverId") or "").strip(),
            autoConnect=bool(data.get("autoConnect", True)),
            syncPcSettings=bool(data.get("syncPcSettings", True)),
            lastFolder=str(data.get("lastFolder") or "").strip(),
            allowInsecureTls=bool(data.get("allowInsecureTls", False)),
            socks5Proxy=str(data.get("socks5Proxy") or "").strip(),
        )


class FnosConfig(PackConfig):
    """Persisted in GD3 UserConfig.json under the `Fnos` section."""

    # Legacy single-server fields (kept for seamless migration & backward compatibility)
    host = ConfigItem("Fnos", "Host", "")
    port = RangeConfigItem("Fnos", "Port", 14371, RangeValidator(1, 65535))
    token = ConfigItem("Fnos", "Token", "")
    autoConnect = ConfigItem("Fnos", "AutoConnect", True, BoolValidator())
    lastNasFolder = ConfigItem("Fnos", "LastNasFolder", "")
    defaultTarget = ConfigItem("Fnos", "DefaultTarget", "pc")
    hostname = ConfigItem("Fnos", "Hostname", "")
    customPlayerPath = ConfigItem("Fnos", "CustomPlayerPath", "")
    syncPcSettings = ConfigItem("Fnos", "SyncPcSettings", True, BoolValidator())

    # Multi-server fields
    serversJson = ConfigItem("Fnos", "ServersJson", "[]")
    activeServerId = ConfigItem("Fnos", "ActiveServerId", "")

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
        """Batch-update legacy connection fields and flush once to UserConfig.json."""
        updates: list[tuple[ConfigItem, Any]] = []
        if host is not None:
            updates.append((self.host, host.strip()))
        if port is not None:
            updates.append((self.port, int(port)))
        if token is not None:
            updates.append((self.token, token.strip()))
        if hostname is not None:
            updates.append((self.hostname, hostname.strip()))
        for item, value in updates:
            cfg.set(item, value, save=False)
        if updates:
            cfg.save()

    def loadServers(self) -> list[ServerProfile]:
        """Load server profiles, auto-migrating legacy scalar host/port/token on first run."""
        raw = str(self.serversJson.value or "[]").strip()
        profiles: list[ServerProfile] = []
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                for entry in parsed:
                    if isinstance(entry, dict):
                        profiles.append(ServerProfile.fromDict(entry))
        except Exception:
            profiles = []

        if not profiles:
            legacyHost = str(self.host.value or "").strip()
            legacyPort = int(self.port.value or 14371)
            legacyToken = str(self.token.value or "").strip()
            legacyName = str(self.hostname.value or "").strip()
            if legacyHost:
                if "://" in legacyHost:
                    url = legacyHost
                else:
                    hostLit = f"[{legacyHost}]" if ":" in legacyHost and not legacyHost.startswith("[") else legacyHost
                    url = f"http://{hostLit}:{legacyPort}"
                migrated = ServerProfile(
                    id="srv_default",
                    name=legacyName or legacyHost,
                    url=url,
                    token=legacyToken,
                    platform="fnos",
                    autoConnect=bool(self.autoConnect.value),
                    syncPcSettings=bool(self.syncPcSettings.value),
                    lastFolder=str(self.lastNasFolder.value or "").strip(),
                )
                profiles = [migrated]
                self.saveServers(profiles, activeId=migrated.id)
            else:
                profiles = [
                    ServerProfile(
                        id="srv_default",
                        name="",
                        url="",
                        token="",
                        platform="fnos",
                        autoConnect=bool(self.autoConnect.value),
                        syncPcSettings=bool(self.syncPcSettings.value),
                        lastFolder=str(self.lastNasFolder.value or "").strip(),
                    )
                ]
        return profiles

    def saveServers(
        self,
        servers: list[ServerProfile],
        *,
        activeId: str | None = None,
    ) -> None:
        """Persist server profiles to UserConfig.json and mirror active server to legacy fields."""
        payload = json.dumps([s.toDict() for s in servers], ensure_ascii=False)
        targetActive = activeId if activeId is not None else str(self.activeServerId.value or "")
        if servers and not any(s.id == targetActive for s in servers):
            targetActive = servers[0].id

        active = next((s for s in servers if s.id == targetActive), servers[0] if servers else None)
        updates: list[tuple[ConfigItem, Any]] = [
            (self.serversJson, payload),
            (self.activeServerId, targetActive),
        ]
        if active is not None:
            ep = Endpoint.parse(active.url)
            updates.extend([
                (self.host, ep.host),
                (self.port, max(1, min(65535, int(ep.port)))),
                (self.token, active.token),
                (self.hostname, active.name or ep.host),
                (self.autoConnect, bool(active.autoConnect)),
                (self.syncPcSettings, bool(active.syncPcSettings)),
                (self.lastNasFolder, active.lastFolder),
            ])
        for item, value in updates:
            cfg.set(item, value, save=False)
        cfg.save()

    def resolveDefaultTarget(self, servers: list[ServerProfile]) -> str:
        """Resolve defaultTarget ('pc', 'nas', or serverId) to 'pc' or a valid serverId."""
        raw = str(self.defaultTarget.value or "pc").strip()
        if raw == "pc" or not servers:
            return "pc"
        if raw == "nas":
            active = str(self.activeServerId.value or "").strip()
            if any(s.id == active for s in servers):
                return active
            return servers[0].id
        if any(s.id == raw for s in servers):
            return raw
        return "pc"
