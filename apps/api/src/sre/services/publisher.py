"""Idempotent publish orchestrator driving the two-phase variant state machine."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from sre.adapters.social.base import (
    MediaAssetPayload,
    PublishStepResult,
    SocialPlatformAdapter,
    VariantPayload,
)
from sre.adapters.social.registry import SocialAdapterRegistry
from sre.adapters.storage.local import LocalDiskStorageClient
from sre.adapters.storage.r2 import StorageClientProtocol
from sre.core.security import validate_media_url
from sre.db.models import (
    MediaAsset,
    PlatformKind,
    PostMediaAsset,
    PostVariant,
    PublishStatus,
)
from sre.services.posts import PostNotFoundError
from sre.services.vault import SocialAccountVaultService

FINALIZE_TIMEOUT = timedelta(minutes=15)


def unknown_result() -> PublishStepResult:
    return PublishStepResult(
        state=PublishStatus.UNKNOWN_OUTCOME,
        error_code="FINALIZE_UNCONFIRMED",
        error_message="Check the platform for an existing post before retrying.",
    )


class PublishOrchestrator:
    """Executes variant publishing safely with DB-committed arming before non-idempotent writes."""

    def __init__(
        self,
        *,
        registry: SocialAdapterRegistry,
        vault_service: SocialAccountVaultService,
        r2_public_base_url: str,
        allowed_media_hosts: list[str],
        storage: StorageClientProtocol | None = None,
    ) -> None:
        self._registry = registry
        self._vault_service = vault_service
        self._r2_public_base_url = r2_public_base_url.rstrip("/")
        self._allowed_media_hosts = allowed_media_hosts
        self._storage = storage

    async def _load_variant(
        self, session: AsyncSession, *, workspace_id: uuid.UUID, variant_id: uuid.UUID
    ) -> PostVariant:
        stmt = (
            select(PostVariant)
            .options(selectinload(PostVariant.post))
            .execution_options(populate_existing=True)
            .where(PostVariant.id == variant_id, PostVariant.workspace_id == workspace_id)
        )
        variant = (await session.execute(stmt)).scalar_one_or_none()
        if variant is None:
            raise PostNotFoundError("Post variant not found in workspace")
        return variant

    async def _load_media_payloads(
        self, session: AsyncSession, *, workspace_id: uuid.UUID, post_id: uuid.UUID
    ) -> list[MediaAssetPayload]:
        stmt = (
            select(MediaAsset)
            .join(PostMediaAsset, PostMediaAsset.media_asset_id == MediaAsset.id)
            .where(PostMediaAsset.post_id == post_id, MediaAsset.workspace_id == workspace_id)
            .order_by(PostMediaAsset.sort_order.asc())
        )
        assets = list((await session.execute(stmt)).scalars())
        payloads: list[MediaAssetPayload] = []
        for asset in assets:
            if isinstance(self._storage, LocalDiskStorageClient):
                url = self._storage.build_public_url(asset.r2_key)
            else:
                url = validate_media_url(
                    f"{self._r2_public_base_url}/{asset.r2_key.lstrip('/')}",
                    self._allowed_media_hosts,
                )
            subtitle_srt: str | None = None
            if asset.subtitle_r2_key and self._storage is not None:
                raw_srt = self._storage.read_object_bytes(r2_key=asset.subtitle_r2_key)
                if raw_srt:
                    subtitle_srt = raw_srt.decode("utf-8", errors="replace")
            payloads.append(
                MediaAssetPayload(
                    asset_id=asset.id,
                    r2_key=asset.r2_key,
                    public_url=url,
                    mime_type=asset.mime_type,
                    byte_size=asset.byte_size,
                    width=asset.width,
                    height=asset.height,
                    duration_sec=asset.duration_sec,
                    alt_text=asset.generated_alt,
                    subtitle_r2_key=asset.subtitle_r2_key,
                    subtitle_srt=subtitle_srt,
                )
            )
        return payloads

    async def _load_cover_metadata(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        cover_asset_id: uuid.UUID | None,
    ) -> tuple[str | None, str | None, int | None]:
        if cover_asset_id is None:
            return None, None, None
        stmt = select(MediaAsset).where(
            MediaAsset.id == cover_asset_id,
            MediaAsset.workspace_id == workspace_id,
            MediaAsset.upload_verified.is_(True),
        )
        cover = (await session.execute(stmt)).scalar_one_or_none()
        if cover is None:
            return None, None, None
        if isinstance(self._storage, LocalDiskStorageClient):
            cover_url = self._storage.build_public_url(cover.r2_key)
        else:
            cover_url = validate_media_url(
                f"{self._r2_public_base_url}/{cover.r2_key.lstrip('/')}",
                self._allowed_media_hosts,
            )
        return cover_url, cover.mime_type, cover.byte_size

    def _apply_result(self, variant: PostVariant, result: PublishStepResult) -> None:
        variant.publish_status = result.state
        if result.pending_data is not None:
            variant.pending_data = result.pending_data
        if result.external_post_id is not None:
            variant.external_post_id = result.external_post_id
        if result.release_url is not None:
            variant.release_url = result.release_url
        variant.error_code = result.error_code
        variant.error_message = result.error_message
        if result.state == PublishStatus.PUBLISHED and variant.published_at is None:
            variant.published_at = datetime.now(UTC)
        if result.state == PublishStatus.FAILED:
            variant.retry_count += 1

    async def execute_variant(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        variant_id: uuid.UUID,
        max_steps: int = 5,
        now_utc: datetime | None = None,
    ) -> PostVariant:
        """Claim the current schedule before reading any state used for a write."""
        now = now_utc or datetime.now(UTC)
        # UPDATE locks the row through preparation even on SQLite. PostgreSQL
        # rechecks the predicate after a concurrent writer commits.
        claim = (
            update(PostVariant)
            .where(
                PostVariant.workspace_id == workspace_id,
                PostVariant.id == variant_id,
                PostVariant.is_enabled.is_(True),
                (
                    (PostVariant.publish_status == PublishStatus.SCHEDULED)
                    & (PostVariant.scheduled_for <= now)
                )
                | PostVariant.publish_status.in_(
                    [PublishStatus.PENDING_MEDIA, PublishStatus.READY_TO_PUBLISH]
                )
                | (
                    (PostVariant.publish_status == PublishStatus.ARMING_FINALIZE)
                    & (PostVariant.updated_at <= now - FINALIZE_TIMEOUT)
                ),
            )
            .values(updated_at=datetime.now(UTC))
            .returning(PostVariant.id)
            .execution_options(synchronize_session=False)
        )
        claimed = await session.scalar(claim)
        variant = await self._load_variant(
            session, workspace_id=workspace_id, variant_id=variant_id
        )
        if claimed is None:
            return variant
        if variant.publish_status == PublishStatus.ARMING_FINALIZE:
            self._apply_result(variant, unknown_result())
            await session.commit()
            return variant

        adapter: SocialPlatformAdapter = self._registry.get(variant.platform)
        access_token = ""
        external_account_id = ""
        account_handle: str | None = None

        if adapter.requires_oauth_token:
            if variant.social_account_id is None:
                self._apply_result(
                    variant,
                    PublishStepResult(
                        state=PublishStatus.FAILED,
                        error_code="AUTH_NOT_CONNECTED",
                        error_message=f"No active {variant.platform.value} account linked.",
                    ),
                )
                await session.commit()
                return variant

            creds = await self._vault_service.get_decrypted_credentials(
                session, workspace_id=workspace_id, account_id=variant.social_account_id
            )
            if creds is None:
                self._apply_result(
                    variant,
                    PublishStepResult(
                        state=PublishStatus.FAILED,
                        error_code="AUTH_MISSING",
                        error_message="Connected account credentials unavailable.",
                    ),
                )
                await session.commit()
                return variant
            access_token = creds.access_token
            external_account_id = creds.external_account_id
            account_handle = creds.account_handle

        media_payloads = await self._load_media_payloads(
            session, workspace_id=workspace_id, post_id=variant.post_id
        )
        cover_url, cover_mime, cover_size = await self._load_cover_metadata(
            session, workspace_id=workspace_id, cover_asset_id=variant.cover_asset_id
        )
        variant_payload = VariantPayload(
            variant_id=variant.id,
            workspace_id=variant.workspace_id,
            platform=variant.platform,
            external_account_id=external_account_id,
            adapted_text=variant.adapted_text,
            title=variant.title,
            seo_keywords=list(variant.seo_keywords),
            alt_text=variant.alt_text,
            made_with_ai=variant.post.made_with_ai,
            account_handle=account_handle,
            cover_public_url=cover_url,
            cover_mime_type=cover_mime,
            cover_byte_size=cover_size,
            thumb_offset_ms=variant.thumb_offset_ms,
        )

        for _ in range(max_steps):
            state = variant.publish_status
            initiating = state == PublishStatus.SCHEDULED
            final_write = state == PublishStatus.READY_TO_PUBLISH or (
                initiating and variant.platform == PlatformKind.FACEBOOK
            )
            if final_write:
                # This commit releases the preparation lock. Other workers now
                # see an armed operation and cannot initiate a second write.
                variant.publish_status = PublishStatus.ARMING_FINALIZE
                armed_at = datetime.now(UTC)
                variant.updated_at = armed_at
                await session.commit()

            try:
                if initiating:
                    result = await adapter.initiate_publish(
                        variant_payload, media_payloads, access_token
                    )
                elif state == PublishStatus.PENDING_MEDIA:
                    result = await adapter.check_status(variant.pending_data or {}, access_token)
                else:
                    result = await adapter.finalize_publish(
                        variant.pending_data or {}, access_token
                    )
                    if result.state == PublishStatus.ARMING_FINALIZE:
                        # LinkedIn supplies a second, adapter-specific confirmation.
                        result = await adapter.finalize_publish(
                            result.pending_data or {}, access_token
                        )
            except (httpx.HTTPError, ValueError, KeyError):
                result = (
                    unknown_result()
                    if final_write
                    else PublishStepResult(
                        state=PublishStatus.FAILED,
                        error_code="NETWORK_INIT_ERROR" if initiating else "NETWORK_POLL_ERROR",
                        error_message="Provider request failed. Check the connection and retry.",
                    )
                )

            if final_write:
                # A delayed response must not overwrite a recovered or retried job.
                owner = await session.scalar(
                    update(PostVariant)
                    .where(
                        PostVariant.id == variant_id,
                        PostVariant.workspace_id == workspace_id,
                        PostVariant.publish_status == PublishStatus.ARMING_FINALIZE,
                        PostVariant.updated_at == armed_at,
                    )
                    .values(updated_at=datetime.now(UTC))
                    .returning(PostVariant.id)
                    .execution_options(synchronize_session=False)
                )
                if owner is None:
                    return await self._load_variant(
                        session, workspace_id=workspace_id, variant_id=variant_id
                    )

            self._apply_result(variant, result)
            if result.state != PublishStatus.READY_TO_PUBLISH and not (
                initiating and result.state == PublishStatus.PENDING_MEDIA
            ):
                break

        await session.commit()
        return variant
