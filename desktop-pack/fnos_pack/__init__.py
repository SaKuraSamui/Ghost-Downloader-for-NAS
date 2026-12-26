"""Ghost Downloader 3 desktop FeaturePack for fnOS NAS Peer Link."""
from __future__ import annotations

from .client import NasClient, NasRpcError, detectLocalPlayers, launchExternalPlayer
from .config import FnosConfig
from .pack import FnosPack
from .task import MergedTaskServiceProxy, NasTask

__all__ = [
    "FnosConfig",
    "FnosPack",
    "MergedTaskServiceProxy",
    "NasClient",
    "NasRpcError",
    "NasTask",
    "detectLocalPlayers",
    "launchExternalPlayer",
]
