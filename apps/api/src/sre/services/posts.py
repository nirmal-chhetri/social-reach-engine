"""Post preparation, Exact Mode guardrails, variant editing, and publish scheduling."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from sre.db.models import (
    MediaAsset,
    PlatformKind,
    Post,
    PostMediaAsset,
    PostVariant,
    PublishStatus,
    SocialAccount,
    UserMode,
)
from sre.services.compatibility import (
    CompatibilityIssue,
    MediaSpec,
    assert_exact_mode_invariant,
    check_platform_compatibility,
)
from sre.services.optimizer import ReachOptimizer

if TYPE_CHECKING:
    from sre.services.publisher import PublishOrchestrator


class PostConflictError(ValueError):
    """Raised when retrying a published, assisted, or ambiguous post variant."""


class PostValidationError(ValueError):
    """Raised when a post violates mode invariants, media state, or compatibility rules."""


class PostNotFoundError(LookupError):
    """Raised when a post or variant does not exist in the requested workspace."""


def compute_idempotency_key(*, variant_id: uuid.UUID, scheduled_for: datetime) -> str:
    """Derive a deterministic SHA-256 idempotency key for a scheduled publish run."""
    epoch = int(scheduled_for.astimezone(UTC).timestamp())
    raw = f"{variant_id}:{epoch}".encode("ascii")
    return hashlib.sha256(raw).hexdigest()


def _serialize_compatibility(
    issues: list[CompatibilityIssue],
) -> dict[str, list[dict[str, str | None]]]:
    errors = [asdict(i) for i in issues if i.severity == "error"]
    warnings = [asdict(i) for i in issues if i.severity == "warning"]
    return {"errors": errors, "warnings": warnings}


class PostService:
    """Coordinates post creation, progressive-disclosure edits, and publish readiness."""

    def __init__(self, optimizer: ReachOptimizer | None = None) -> None:
        self._optimizer = optimizer or ReachOptimizer()

    async def _load_ordered_media(
        self, session: AsyncSession, *, workspace_id: uuid.UUID, media_ids: list[uuid.UUID]
    ) -> list[MediaAsset]:
        if not media_ids:
            return []
        stmt = select(MediaAsset).where(
            MediaAsset.workspace_id == workspace_id,
            MediaAsset.id.in_(media_ids),
        )
        rows = {asset.id: asset for asset in (await session.execute(stmt)).scalars()}
        ordered: list[MediaAsset] = []
        for mid in media_ids:
            asset = rows.get(mid)
            if asset is None:
                raise PostValidationError(f"Media asset {mid} not found in workspace")
            if not asset.upload_verified:
                raise PostValidationError(f"Media asset {mid} has not completed R2 verification")
            ordered.append(asset)
        return ordered

    async def _get_post_media(
        self, session: AsyncSession, *, post_id: uuid.UUID
    ) -> list[MediaAsset]:
        stmt = (
            select(MediaAsset)
            .join(PostMediaAsset, PostMediaAsset.media_asset_id == MediaAsset.id)
            .where(PostMediaAsset.post_id == post_id)
            .order_by(PostMediaAsset.sort_order.asc())
        )
        return list((await session.execute(stmt)).scalars())

    async def prepare_post(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        mode: UserMode,
        raw_text: str,
        source_url: str | None,
        media_asset_ids: list[uuid.UUID],
        target_platforms: list[PlatformKind] | None = None,
        target_account_ids: list[uuid.UUID] | None = None,
        made_with_ai: bool = False,
        platform_titles: dict[PlatformKind, str] | None = None,
    ) -> Post:
        """Create a draft Post and per-account/platform variants with compatibility checks."""
        raw_platforms = target_platforms or []
        raw_account_ids = target_account_ids or []
        if not raw_platforms and not raw_account_ids:
            raise PostValidationError("At least one target channel or platform is required")
        if not raw_text.strip() and not media_asset_ids and not (source_url and source_url.strip()):
            raise PostValidationError(
                "Post requires non-empty copy, a source URL, or verified media"
            )
        dedup_platforms = list(dict.fromkeys(raw_platforms))
        dedup_account_ids = list(dict.fromkeys(raw_account_ids))
        dedup_media_ids = list(dict.fromkeys(media_asset_ids))
        media_assets = await self._load_ordered_media(
            session, workspace_id=workspace_id, media_ids=dedup_media_ids
        )

        selected_accounts: list[SocialAccount] = []
        if dedup_account_ids:
            sel_stmt = select(SocialAccount).where(
                SocialAccount.workspace_id == workspace_id,
                SocialAccount.id.in_(dedup_account_ids),
                SocialAccount.status == "active",
            )
            by_id = {acct.id: acct for acct in (await session.execute(sel_stmt)).scalars()}
            for aid in dedup_account_ids:
                acct = by_id.get(aid)
                if acct is None:
                    raise PostValidationError(f"Connected account {aid} not found in workspace")
                selected_accounts.append(acct)

        accounts_by_platform: dict[PlatformKind, SocialAccount] = {}
        if dedup_platforms:
            acct_stmt = select(SocialAccount).where(
                SocialAccount.workspace_id == workspace_id,
                SocialAccount.platform.in_(dedup_platforms),
                SocialAccount.status == "active",
            )
            accounts_by_platform = {
                acct.platform: acct for acct in (await session.execute(acct_stmt)).scalars()
            }

        targets: list[tuple[PlatformKind, SocialAccount | None, str]] = []
        seen_keys: set[str] = set()
        for acct in selected_accounts:
            tkey = str(acct.id)
            if tkey not in seen_keys:
                seen_keys.add(tkey)
                targets.append((acct.platform, acct, tkey))
        for platform in dedup_platforms:
            acct = accounts_by_platform.get(platform)
            tkey = str(acct.id) if acct is not None else f"platform:{platform.value}"
            if tkey not in seen_keys:
                seen_keys.add(tkey)
                targets.append((platform, acct, tkey))

        post = Post(
            workspace_id=workspace_id,
            mode=mode,
            raw_text=raw_text,
            source_url=source_url,
            made_with_ai=made_with_ai,
            status="draft",
        )
        session.add(post)
        await session.flush()

        for idx, asset in enumerate(media_assets):
            session.add(PostMediaAsset(post_id=post.id, media_asset_id=asset.id, sort_order=idx))

        titles = platform_titles or {}
        batch_platforms = list(dict.fromkeys(plat for plat, _, _ in targets))
        drafts = await self._optimizer.prepare_variants_batch(
            session,
            workspace_id=workspace_id,
            mode=mode,
            platforms=batch_platforms,
            raw_text=raw_text,
            source_url=source_url,
            media_assets=media_assets,
            platform_titles=titles,
        )
        for platform, acct, target_key in targets:
            draft = drafts[platform]
            assert_exact_mode_invariant(
                mode=mode, raw_text=raw_text, adapted_text=draft.adapted_text
            )
            variant_specs = [
                MediaSpec(
                    mime_type=a.mime_type,
                    duration_sec=a.duration_sec,
                    alt_text=draft.alt_text or a.generated_alt,
                )
                for a in media_assets
            ]
            issues = check_platform_compatibility(
                platform=platform,
                text=draft.adapted_text,
                title=draft.title,
                media=variant_specs,
                tags=draft.seo_keywords,
            )
            variant_id = uuid.uuid4()
            variant = PostVariant(
                id=variant_id,
                workspace_id=workspace_id,
                post_id=post.id,
                social_account_id=acct.id if acct is not None else None,
                platform=platform,
                target_key=target_key,
                is_enabled=True,
                adapted_text=draft.adapted_text,
                title=draft.title,
                seo_keywords=draft.seo_keywords,
                alt_text=draft.alt_text,
                structure_tags=draft.structure_tags,
                compatibility=_serialize_compatibility(issues),
                idempotency_key=f"draft:{variant_id}",
                publish_status=PublishStatus.DRAFT,
            )
            session.add(variant)

        await session.flush()
        return await self.get_post(session, workspace_id=workspace_id, post_id=post.id)

    async def get_post(
        self, session: AsyncSession, *, workspace_id: uuid.UUID, post_id: uuid.UUID
    ) -> Post:
        """Load a Post and its variants strictly scoped by workspace_id."""
        stmt = (
            select(Post)
            .options(selectinload(Post.variants))
            .where(Post.id == post_id, Post.workspace_id == workspace_id)
        )
        post = (await session.execute(stmt)).scalar_one_or_none()
        if post is None:
            raise PostNotFoundError("Post not found in workspace")
        return post

    async def update_variant(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        post_id: uuid.UUID,
        platform: PlatformKind | None = None,
        variant_id: uuid.UUID | None = None,
        is_enabled: bool | None = None,
        adapted_text: str | None = None,
        title: str | None = None,
        seo_keywords: list[str] | None = None,
        alt_text: str | None = None,
    ) -> PostVariant:
        """Apply single-variant edits from the Pre-Flight Review Card and re-validate rules."""
        post = await self.get_post(session, workspace_id=workspace_id, post_id=post_id)
        if variant_id is not None:
            variant = next((v for v in post.variants if v.id == variant_id), None)
        elif platform is not None:
            variant = next((v for v in post.variants if v.platform == platform), None)
        else:
            variant = None
        if variant is None:
            raise PostNotFoundError("Target variant not found for post")
        resolved_platform = variant.platform
        if variant.publish_status not in (
            PublishStatus.DRAFT,
            PublishStatus.FAILED,
            PublishStatus.SCHEDULED,
        ):
            raise PostValidationError(
                f"Cannot edit variant while in status {variant.publish_status.value}"
            )

        if adapted_text is not None:
            if post.mode == UserMode.EXACT and adapted_text != post.raw_text:
                raise PostValidationError(
                    "Cannot modify adapted_text while Exact Mode is active; switch off Exact Mode first."
                )
            variant.adapted_text = adapted_text
        if is_enabled is not None:
            variant.is_enabled = is_enabled
        if title is not None:
            variant.title = title
        if seo_keywords is not None:
            variant.seo_keywords = list(seo_keywords)
        if alt_text is not None:
            variant.alt_text = alt_text

        media_assets = await self._get_post_media(session, post_id=post.id)
        specs = [
            MediaSpec(
                mime_type=a.mime_type,
                duration_sec=a.duration_sec,
                alt_text=variant.alt_text or a.generated_alt,
            )
            for a in media_assets
        ]
        issues = check_platform_compatibility(
            platform=resolved_platform,
            text=variant.adapted_text,
            title=variant.title,
            media=specs,
            tags=variant.seo_keywords,
        )
        variant.compatibility = _serialize_compatibility(issues)
        await session.flush()
        return variant

    async def schedule_post(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        post_id: uuid.UUID,
        scheduled_for: datetime | None = None,
    ) -> Post:
        """Verify zero compatibility errors on enabled variants and assign idempotency keys."""
        post = await self.get_post(session, workspace_id=workspace_id, post_id=post_id)
        enabled_variants = [v for v in post.variants if v.is_enabled]
        if not enabled_variants:
            raise PostValidationError("At least one platform variant must be enabled to publish")

        blocking_errors: list[str] = []
        for variant in enabled_variants:
            assert_exact_mode_invariant(
                mode=post.mode, raw_text=post.raw_text, adapted_text=variant.adapted_text
            )
            errors = variant.compatibility.get("errors", [])
            if errors:
                codes = ", ".join(str(e.get("code", "ERROR")) for e in errors)
                blocking_errors.append(f"{variant.platform.value}: {codes}")

        if blocking_errors:
            raise PostValidationError(
                f"Resolve compatibility errors before publishing: {'; '.join(blocking_errors)}"
            )

        raw_target = scheduled_for or datetime.now(UTC)
        if raw_target.tzinfo is None:
            raw_target = raw_target.replace(tzinfo=UTC)
        target_time = raw_target.astimezone(UTC)
        for variant in enabled_variants:
            if variant.publish_status in (
                PublishStatus.PUBLISHED,
                PublishStatus.UNKNOWN_OUTCOME,
                PublishStatus.ASSISTED_READY,
            ):
                continue
            variant.scheduled_for = target_time
            variant.idempotency_key = compute_idempotency_key(
                variant_id=variant.id, scheduled_for=target_time
            )
            variant.publish_status = PublishStatus.SCHEDULED
            variant.error_code = None
            variant.error_message = None

        post.status = "scheduled"
        await session.flush()
        return post

    async def list_posts(
        self, session: AsyncSession, *, workspace_id: uuid.UUID, limit: int = 25
    ) -> list[Post]:
        """Return workspace posts ordered newest-first with variant summaries."""
        stmt = (
            select(Post)
            .options(selectinload(Post.variants))
            .where(Post.workspace_id == workspace_id)
            .order_by(Post.created_at.desc())
            .limit(limit)
        )
        return list((await session.execute(stmt)).scalars())

    async def retry_variant(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID,
        variant_id: uuid.UUID,
        orchestrator: PublishOrchestrator,
        allow_unknown_override: bool = False,
    ) -> PostVariant:
        """Safely retry a failed variant while guarding UNKNOWN_OUTCOME double-posts."""
        stmt = select(PostVariant).where(
            PostVariant.id == variant_id,
            PostVariant.workspace_id == workspace_id,
        )
        variant = (await session.execute(stmt)).scalar_one_or_none()
        if variant is None:
            raise PostNotFoundError("Post variant not found in workspace")

        if variant.publish_status in (PublishStatus.PUBLISHED, PublishStatus.ASSISTED_READY):
            raise PostConflictError(
                f"Variant already completed with status {variant.publish_status.value}."
            )
        if variant.publish_status == PublishStatus.UNKNOWN_OUTCOME and not allow_unknown_override:
            raise PostConflictError(
                "Variant has UNKNOWN_OUTCOME. Confirm on platform before forcing a retry."
            )

        variant.publish_status = PublishStatus.DRAFT
        variant.error_code = None
        variant.error_message = None
        await session.flush()
        return await orchestrator.execute_variant(
            session, workspace_id=workspace_id, variant_id=variant.id
        )
