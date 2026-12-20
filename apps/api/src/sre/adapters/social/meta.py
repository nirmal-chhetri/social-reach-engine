"""Meta Graph API v25.0 adapters for Instagram Professional and Facebook Pages."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from sre.adapters.social.base import (
    MediaAssetPayload,
    OAuthTokenBundle,
    PublishStepResult,
    RawPlatformMetrics,
    SocialPlatformAdapter,
    VariantPayload,
    publish_error_state,
)
from sre.core.security import validate_media_url
from sre.db.models import PlatformKind, PublishStatus

META_GRAPH_API_VERSION = "v25.0"
_GRAPH_BASE = f"https://graph.facebook.com/{META_GRAPH_API_VERSION}"


class InstagramAdapter(SocialPlatformAdapter):
    """Meta Graph API adapter implementing container creation, status polling, and publish."""

    platform = PlatformKind.INSTAGRAM

    def __init__(
        self,
        http_client: httpx.AsyncClient,
        *,
        allowed_media_hosts: list[str],
        app_id: str = "",
        app_secret: str = "",
    ) -> None:
        self._http = http_client
        self._allowed_media_hosts = allowed_media_hosts
        self._app_id = app_id
        self._app_secret = app_secret

    async def initiate_publish(
        self,
        variant: VariantPayload,
        media: list[MediaAssetPayload],
        access_token: str,
    ) -> PublishStepResult:
        if not media:
            return PublishStepResult(
                state=PublishStatus.FAILED,
                error_code="IG_MEDIA_REQUIRED",
                error_message="Instagram requires at least one media attachment.",
            )

        ig_id = variant.external_account_id
        is_carousel = len(media) > 1
        container_ids: list[str] = []

        for item in media:
            public_url = validate_media_url(item.public_url, self._allowed_media_hosts)
            is_video = item.mime_type.startswith("video/")
            params: dict[str, str] = {"access_token": access_token}

            if is_video:
                params["video_url"] = public_url
                params["media_type"] = "VIDEO" if is_carousel else "REELS"
                if not is_carousel:
                    if variant.cover_public_url:
                        safe_cover_url = validate_media_url(
                            variant.cover_public_url, self._allowed_media_hosts
                        )
                        params["cover_url"] = safe_cover_url
                    elif variant.thumb_offset_ms is not None:
                        params["thumb_offset"] = str(variant.thumb_offset_ms)
            else:
                params["image_url"] = public_url
                alt = item.alt_text or variant.alt_text
                if alt and not is_carousel:
                    params["alt_text"] = alt[:1000]

            if is_carousel:
                params["is_carousel_item"] = "true"
            else:
                params["caption"] = variant.adapted_text
                if variant.made_with_ai:
                    params["is_ai_generated"] = "true"

            resp = await self._http.post(f"{_GRAPH_BASE}/{ig_id}/media", data=params)
            if resp.status_code in (401, 403):
                return PublishStepResult(
                    state=PublishStatus.FAILED,
                    error_code="AUTH_REVOKED",
                    error_message="Instagram access token expired or unauthorized.",
                )
            if resp.status_code >= 400:
                return PublishStepResult(
                    state=PublishStatus.FAILED,
                    error_code=f"IG_CONTAINER_{resp.status_code}",
                    error_message=resp.text[:300],
                )
            creation_id = str(resp.json().get("id", ""))
            if not creation_id:
                return PublishStepResult(
                    state=PublishStatus.FAILED,
                    error_code="IG_MISSING_CONTAINER_ID",
                    error_message="Meta did not return a container creation ID.",
                )
            container_ids.append(creation_id)

        pending: dict[str, Any] = {
            "ig_id": ig_id,
            "containers": container_ids,
            "post_type": "carousel" if is_carousel else "single",
            "caption": variant.adapted_text,
            "made_with_ai": variant.made_with_ai,
            "account_handle": variant.account_handle or "",
        }
        return PublishStepResult(state=PublishStatus.PENDING_MEDIA, pending_data=pending)

    async def _get_container_status(self, container_id: str, access_token: str) -> str:
        resp = await self._http.get(
            f"{_GRAPH_BASE}/{container_id}",
            params={"fields": "status_code", "access_token": access_token},
        )
        if resp.status_code >= 400:
            return f"HTTP_{resp.status_code}"
        return str(resp.json().get("status_code", "IN_PROGRESS"))

    async def check_status(
        self,
        pending_data: dict[str, Any],
        access_token: str,
    ) -> PublishStepResult:
        handle = str(pending_data.get("account_handle") or "").lstrip("@")
        carousel_id = pending_data.get("carousel_id")
        if carousel_id:
            status_code = await self._get_container_status(str(carousel_id), access_token)
            if status_code == "IN_PROGRESS":
                return PublishStepResult(
                    state=PublishStatus.PENDING_MEDIA, pending_data=pending_data
                )
            if status_code == "PUBLISHED":
                return PublishStepResult(
                    state=PublishStatus.PUBLISHED,
                    external_post_id=str(carousel_id),
                    release_url=f"https://www.instagram.com/{handle}" if handle else None,
                )
            if status_code in ("ERROR", "EXPIRED") or status_code.startswith("HTTP_"):
                return PublishStepResult(
                    state=PublishStatus.FAILED,
                    error_code=f"IG_STATUS_{status_code}",
                    error_message=f"Instagram carousel container failed ({status_code}).",
                )
            return PublishStepResult(
                state=PublishStatus.READY_TO_PUBLISH, pending_data=pending_data
            )

        for container_id in pending_data.get("containers", []):
            status_code = await self._get_container_status(str(container_id), access_token)
            if status_code == "IN_PROGRESS":
                return PublishStepResult(
                    state=PublishStatus.PENDING_MEDIA, pending_data=pending_data
                )
            if status_code == "PUBLISHED" and pending_data.get("post_type") == "single":
                return PublishStepResult(
                    state=PublishStatus.PUBLISHED,
                    external_post_id=str(container_id),
                    release_url=f"https://www.instagram.com/{handle}" if handle else None,
                )
            if status_code in ("ERROR", "EXPIRED") or status_code.startswith("HTTP_"):
                return PublishStepResult(
                    state=PublishStatus.FAILED,
                    error_code=f"IG_STATUS_{status_code}",
                    error_message=f"Instagram container {container_id} failed ({status_code}).",
                )

        return PublishStepResult(state=PublishStatus.READY_TO_PUBLISH, pending_data=pending_data)

    async def finalize_publish(
        self,
        pending_data: dict[str, Any],
        access_token: str,
    ) -> PublishStepResult:
        ig_id = str(pending_data["ig_id"])
        containers = [str(c) for c in pending_data.get("containers", [])]
        creation_id = str(pending_data.get("carousel_id") or containers[0])

        if pending_data.get("post_type") == "carousel" and not pending_data.get("carousel_id"):
            carousel_params: dict[str, str] = {
                "media_type": "CAROUSEL",
                "children": ",".join(containers),
                "caption": str(pending_data.get("caption", "")),
                "access_token": access_token,
            }
            if pending_data.get("made_with_ai"):
                carousel_params["is_ai_generated"] = "true"
            carousel_resp = await self._http.post(
                f"{_GRAPH_BASE}/{ig_id}/media", data=carousel_params
            )
            if carousel_resp.status_code >= 400:
                return PublishStepResult(
                    state=PublishStatus.FAILED,
                    error_code=f"IG_CAROUSEL_{carousel_resp.status_code}",
                    error_message=carousel_resp.text[:300],
                )
            carousel_id = str(carousel_resp.json().get("id", ""))
            if not carousel_id:
                return PublishStepResult(
                    state=PublishStatus.FAILED,
                    error_code="IG_MISSING_CAROUSEL_ID",
                    error_message="Meta did not return a carousel container ID.",
                )
            creation_id = carousel_id

        pub_resp = await self._http.post(
            f"{_GRAPH_BASE}/{ig_id}/media_publish",
            data={"creation_id": creation_id, "access_token": access_token},
        )
        if pub_resp.status_code >= 400:
            return PublishStepResult(
                state=publish_error_state(pub_resp.status_code),
                error_code=f"IG_PUBLISH_{pub_resp.status_code}",
                error_message=pub_resp.text[:300],
            )
        media_id = str(pub_resp.json().get("id", creation_id))
        handle = str(pending_data.get("account_handle") or "").lstrip("@")
        return PublishStepResult(
            state=PublishStatus.PUBLISHED,
            external_post_id=media_id,
            release_url=f"https://www.instagram.com/{handle}" if handle else None,
        )

    async def fetch_metrics(
        self,
        external_post_id: str,
        access_token: str,
    ) -> RawPlatformMetrics | None:
        resp = await self._http.get(
            f"{_GRAPH_BASE}/{external_post_id}/insights",
            params={
                "metric": "views,reach,likes,comments,shares,saved",
                "access_token": access_token,
            },
        )
        if resp.status_code >= 400:
            return None
        metrics_map: dict[str, int] = {}
        for entry in resp.json().get("data", []):
            name = str(entry.get("name", ""))
            vals = entry.get("values", [])
            if vals:
                metrics_map[name] = int(vals[0].get("value", 0))
        return RawPlatformMetrics(
            impressions=metrics_map.get("reach", 0),
            views=metrics_map.get("views", 0),
            likes=metrics_map.get("likes", 0),
            comments=metrics_map.get("comments", 0),
            shares_sends=metrics_map.get("shares", 0),
            saves=metrics_map.get("saved", 0),
        )

    async def refresh_token(self, refresh_token: str) -> OAuthTokenBundle:
        resp = await self._http.get(
            f"{_GRAPH_BASE}/oauth/access_token",
            params={
                "grant_type": "fb_exchange_token",
                "client_id": self._app_id,
                "client_secret": self._app_secret,
                "fb_exchange_token": refresh_token,
            },
        )
        resp.raise_for_status()
        data = resp.json()
        expires_in = int(data.get("expires_in", 5184000))
        new_token = str(data["access_token"])
        return OAuthTokenBundle(
            access_token=new_token,
            refresh_token=new_token,
            expires_at=datetime.now(UTC) + timedelta(seconds=expires_in),
        )


class FacebookAdapter(SocialPlatformAdapter):
    """Meta Graph API v25.0 adapter for Facebook Pages."""

    platform = PlatformKind.FACEBOOK

    def __init__(self, http_client: httpx.AsyncClient, *, allowed_media_hosts: list[str]) -> None:
        self._http = http_client
        self._allowed_media_hosts = allowed_media_hosts

    async def initiate_publish(
        self,
        variant: VariantPayload,
        media: list[MediaAssetPayload],
        access_token: str,
    ) -> PublishStepResult:
        page_id = variant.external_account_id
        if not media:
            resp = await self._http.post(
                f"{_GRAPH_BASE}/{page_id}/feed",
                data={"message": variant.adapted_text, "access_token": access_token},
            )
            if resp.status_code >= 400:
                return PublishStepResult(
                    state=publish_error_state(resp.status_code),
                    error_code=f"FB_FEED_{resp.status_code}",
                    error_message=resp.text[:300],
                )
            post_id = str(resp.json().get("id", ""))
            return PublishStepResult(
                state=PublishStatus.PUBLISHED,
                external_post_id=post_id,
                release_url=f"https://www.facebook.com/{post_id}",
            )

        first = media[0]
        public_url = validate_media_url(first.public_url, self._allowed_media_hosts)
        if first.mime_type.startswith("video/"):
            resp = await self._http.post(
                f"{_GRAPH_BASE}/{page_id}/videos",
                data={
                    "file_url": public_url,
                    "description": variant.adapted_text,
                    **({"title": variant.title} if variant.title else {}),
                    "access_token": access_token,
                },
            )
        else:
            resp = await self._http.post(
                f"{_GRAPH_BASE}/{page_id}/photos",
                data={
                    "url": public_url,
                    "caption": variant.adapted_text,
                    "access_token": access_token,
                },
            )
        if resp.status_code >= 400:
            return PublishStepResult(
                state=publish_error_state(resp.status_code),
                error_code=f"FB_MEDIA_{resp.status_code}",
                error_message=resp.text[:300],
            )
        post_id = str(resp.json().get("post_id") or resp.json().get("id", ""))
        return PublishStepResult(
            state=PublishStatus.PUBLISHED,
            external_post_id=post_id,
            release_url=f"https://www.facebook.com/{post_id}",
        )

    async def check_status(
        self, pending_data: dict[str, Any], access_token: str
    ) -> PublishStepResult:
        return PublishStepResult(state=PublishStatus.READY_TO_PUBLISH, pending_data=pending_data)

    async def finalize_publish(
        self, pending_data: dict[str, Any], access_token: str
    ) -> PublishStepResult:
        return PublishStepResult(
            state=PublishStatus.FAILED,
            error_code="FB_UNEXPECTED_FINALIZE",
            error_message="Facebook Page posts finalize synchronously during initiate_publish.",
        )

    async def fetch_metrics(
        self, external_post_id: str, access_token: str
    ) -> RawPlatformMetrics | None:
        resp = await self._http.get(
            f"{_GRAPH_BASE}/{external_post_id}/insights",
            params={
                "metric": "post_impressions_unique,post_reactions_by_type_total",
                "access_token": access_token,
            },
        )
        if resp.status_code >= 400:
            return None
        impressions = 0
        likes = 0
        for entry in resp.json().get("data", []):
            if entry.get("name") == "post_impressions_unique" and entry.get("values"):
                impressions = int(entry["values"][0].get("value", 0))
            elif entry.get("name") == "post_reactions_by_type_total" and entry.get("values"):
                val = entry["values"][0].get("value", {})
                if isinstance(val, dict):
                    likes = sum(int(v) for v in val.values())
        return RawPlatformMetrics(impressions=impressions, likes=likes)

    async def refresh_token(self, refresh_token: str) -> OAuthTokenBundle:
        return OAuthTokenBundle(access_token=refresh_token, refresh_token=refresh_token)
