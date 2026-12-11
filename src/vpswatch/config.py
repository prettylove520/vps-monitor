"""Settings from environment variables (VPSWATCH_*)."""

from __future__ import annotations

import ipaddress
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

Network = ipaddress.IPv4Network | ipaddress.IPv6Network


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    host: str = "127.0.0.1"
    port: int = 18080
    cookie_secure: bool = True
    # Connections from these addresses may set X-Forwarded-For. The app listens on localhost behind nginx.
    trusted_proxies: tuple[Network, ...] = (
        ipaddress.ip_network("127.0.0.1/32"),
        ipaddress.ip_network("::1/128"),
    )
    max_concurrency: int = 4
    host_spacing: float = 10.0  # seconds between two polls of the same host

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Settings:
        proxies = env.get("VPSWATCH_TRUSTED_PROXIES", "127.0.0.1/32,::1/128")
        return cls(
            data_dir=Path(env.get("VPSWATCH_DATA", "./data")),
            host=env.get("VPSWATCH_HOST", "127.0.0.1"),
            port=int(env.get("VPSWATCH_PORT", "18080")),
            cookie_secure=env.get("VPSWATCH_COOKIE_SECURE", "1") == "1",
            trusted_proxies=tuple(
                ipaddress.ip_network(x.strip(), strict=False) for x in proxies.split(",") if x.strip()
            ),
            max_concurrency=int(env.get("VPSWATCH_MAX_CONCURRENCY", "4")),
            host_spacing=float(env.get("VPSWATCH_HOST_SPACING", "10")),
        )
