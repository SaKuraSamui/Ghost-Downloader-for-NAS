"""fnOS thin config overlay on top of upstream Ghost-Downloader-3 AndroidConfig."""
from __future__ import annotations

from upstream_cfg import *  # noqa: F401, F403
from upstream_cfg import AndroidConfig, BoolValidator, ConfigItem, RangeConfigItem, RangeValidator, cfg

# fnOS-specific config overrides & additions (zero copy of upstream validators/items)
AndroidConfig.isLoopbackOnly = ConfigItem("Network", "IsLoopbackOnly", False, BoolValidator())
AndroidConfig.shouldUseSystemDns = ConfigItem("Network", "ShouldUseSystemDns", True, BoolValidator())
AndroidConfig.shouldCheckUpdateAtStartup = ConfigItem("Software", "CheckUpdateAtStartUp", False, BoolValidator())
AndroidConfig.hasCompletedOobe = ConfigItem("Software", "HasCompletedOobe", True, BoolValidator())
AndroidConfig.isBrowserExtensionEnabled = ConfigItem("Browser", "EnableBrowserExtension", False, BoolValidator())
AndroidConfig.isPeerLinkEnabled = ConfigItem("PeerLink", "Enabled", True, BoolValidator())
AndroidConfig.peerLinkPort = RangeConfigItem("PeerLink", "Port", 14371, RangeValidator(1024, 65535))
AndroidConfig.peerLinkToken = ConfigItem("PeerLink", "Token", "")
AndroidConfig.serverId = ConfigItem("PeerLink", "ServerId", "")
AndroidConfig.allowRemotePairing = ConfigItem("PeerLink", "AllowRemotePairing", True, BoolValidator())
AndroidConfig.isDiscoverEnabled = ConfigItem("PeerLink", "DiscoverEnabled", True, BoolValidator())
AndroidConfig._index = AndroidConfig.index
AndroidConfig.file = property(lambda self: self._path or "")
cfg.index()
