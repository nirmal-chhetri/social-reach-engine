"""Registry resolving PlatformKind enums to concrete SocialPlatformAdapter instances."""

from __future__ import annotations

import httpx

from sre.adapters.social.base import SocialPlatformAdapter
from sre.adapters.social.linkedin import LinkedInAdapter
from sre.adapters.social.meta import FacebookAdapter, InstagramAdapter
from sre.adapters.social.youtube_and_x import XAssistedIntentAdapter, YouTubeAdapter
from sre.db.models import PlatformKind


class SocialAdapterRegistry:
    """Lookup table of configured social platform adapters."""

    def __init__(self, adapters: dict[PlatformKind, SocialPlatformAdapter]) -> None:
        self._adapters = dict(adapters)

    def get(self, platform: PlatformKind) -> SocialPlatformAdapter:
        adapter = self._adapters.get(platform)
        if adapter is None:
            raise LookupError(f"No social adapter configured for platform: {platform.value}")
        return adapter

    @classmethod
    def build_default(
        cls,
        http_client: httpx.AsyncClient,
        *,
        allowed_media_hosts: list[str],
    ) -> SocialAdapterRegistry:
        """Build default Phase 1 adapter registry backed by direct OAuth + X Web Intent."""
        adapters: dict[PlatformKind, SocialPlatformAdapter] = {
            PlatformKind.LINKEDIN: LinkedInAdapter(
                http_client, allowed_media_hosts=allowed_media_hosts
            ),
            PlatformKind.INSTAGRAM: InstagramAdapter(
                http_client, allowed_media_hosts=allowed_media_hosts
            ),
            PlatformKind.FACEBOOK: FacebookAdapter(
                http_client, allowed_media_hosts=allowed_media_hosts
            ),
            PlatformKind.YOUTUBE: YouTubeAdapter(
                http_client, allowed_media_hosts=allowed_media_hosts, force_private_draft=True
            ),
            PlatformKind.X: XAssistedIntentAdapter(),
        }
        return cls(adapters)
