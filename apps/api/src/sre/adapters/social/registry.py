"""Registry resolving PlatformKind enums to concrete SocialPlatformAdapter instances."""

from __future__ import annotations

from typing import TYPE_CHECKING

import httpx

from sre.adapters.social.base import SocialPlatformAdapter
from sre.adapters.social.linkedin import LinkedInAdapter
from sre.adapters.social.meta import FacebookAdapter, InstagramAdapter
from sre.adapters.social.tiktok import TikTokAdapter
from sre.adapters.social.youtube_and_x import XAssistedIntentAdapter, YouTubeAdapter
from sre.db.models import PlatformKind

if TYPE_CHECKING:
    from sre.core.config import Settings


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
        settings: Settings | None = None,
    ) -> SocialAdapterRegistry:
        """Build default Phase 1 adapter registry backed by direct OAuth + X Web Intent."""
        linkedin_cid = settings.linkedin_client_id if settings else ""
        linkedin_csec = settings.linkedin_client_secret.get_secret_value() if settings else ""
        meta_app_id = settings.meta_app_id if settings else ""
        meta_app_sec = settings.meta_app_secret.get_secret_value() if settings else ""
        google_cid = settings.google_client_id if settings else ""
        google_csec = settings.google_client_secret.get_secret_value() if settings else ""
        yt_private = settings.youtube_force_private_draft if settings else True
        tiktok_ckey = settings.tiktok_client_key if settings else ""
        tiktok_csec = settings.tiktok_client_secret.get_secret_value() if settings else ""

        adapters: dict[PlatformKind, SocialPlatformAdapter] = {
            PlatformKind.LINKEDIN: LinkedInAdapter(
                http_client,
                allowed_media_hosts=allowed_media_hosts,
                client_id=linkedin_cid,
                client_secret=linkedin_csec,
            ),
            PlatformKind.INSTAGRAM: InstagramAdapter(
                http_client,
                allowed_media_hosts=allowed_media_hosts,
                app_id=meta_app_id,
                app_secret=meta_app_sec,
            ),
            PlatformKind.FACEBOOK: FacebookAdapter(
                http_client, allowed_media_hosts=allowed_media_hosts
            ),
            PlatformKind.YOUTUBE: YouTubeAdapter(
                http_client,
                allowed_media_hosts=allowed_media_hosts,
                client_id=google_cid,
                client_secret=google_csec,
                force_private_draft=yt_private,
            ),
            PlatformKind.TIKTOK: TikTokAdapter(
                http_client,
                allowed_media_hosts=allowed_media_hosts,
                client_key=tiktok_ckey,
                client_secret=tiktok_csec,
            ),
            PlatformKind.X: XAssistedIntentAdapter(),
        }
        return cls(adapters)
