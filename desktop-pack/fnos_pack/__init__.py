"""Ghost Downloader 3 desktop FeaturePack for fnOS / Docker NAS Peer Link."""
from __future__ import annotations

from .client import (
    Endpoint,
    NasClient,
    NasCluster,
    NasRpcError,
    detectLocalPlayers,
    discoverServers,
    invalidateLocalPlayersCache,
    launchExternalPlayer,
)
from .config import FnosConfig, ServerProfile
from .pack import FnosPack
from .task import MergedTaskServiceProxy, NasTask

__all__ = [
    "Endpoint",
    "FnosConfig",
    "FnosPack",
    "MergedTaskServiceProxy",
    "NasClient",
    "NasCluster",
    "NasRpcError",
    "NasTask",
    "ServerProfile",
    "detectLocalPlayers",
    "discoverServers",
    "invalidateLocalPlayersCache",
    "launchExternalPlayer",
]
