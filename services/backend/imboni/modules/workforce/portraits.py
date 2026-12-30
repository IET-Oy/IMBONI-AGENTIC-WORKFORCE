"""Pictures of AI employees. Every upload is drawn again on the server, which removes
location data and anything else that isn't the picture."""

import contextlib
import io
from uuid import UUID, uuid4

from fastapi.concurrency import run_in_threadpool
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field

from imboni.adapters.storage import Storage
from imboni.core.context import WorkspaceContext, lock_workspace
from imboni.core.db import fetch_one
from imboni.core.errors import AppError
from imboni.core.permissions import Permission
from imboni.modules.entitlements import service as entitlements
from imboni.modules.workforce import agents
from imboni.modules.workforce.agents import Agent

MAX_BYTES = 5 * 1024 * 1024
_MAX_PIXELS = 40_000_000
_SIZE = 512


class Crop(BaseModel):
    """The square to keep, as fractions of the picture after it is turned upright.
    Width is a fraction of the picture's width; the square is as high as it is wide."""

    left: float = Field(ge=0, le=1)
    top: float = Field(ge=0, le=1)
    width: float = Field(gt=0, le=1)


def redraw(content: bytes, crop: Crop | None, size: int = _SIZE) -> bytes:
    try:
        with Image.open(io.BytesIO(content), formats=("JPEG", "PNG", "WEBP")) as opened:
            # Read from the header, before any pixels are unpacked.
            if opened.width * opened.height > _MAX_PIXELS:
                raise AppError(422, "image_too_large", "This picture has too many pixels.")
            upright = ImageOps.exif_transpose(opened).convert("RGBA")
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise AppError(422, "invalid_image", "Choose a JPEG, PNG or WebP picture.") from exc
    if crop:
        side = min(max(round(crop.width * upright.width), 1), *upright.size)
        left = min(round(crop.left * upright.width), upright.width - side)
        top = min(round(crop.top * upright.height), upright.height - side)
    else:
        side = min(upright.size)
        left, top = (upright.width - side) // 2, (upright.height - side) // 2
    square = upright.crop((left, top, left + side, top + side)).resize((size, size))
    canvas = Image.new("RGB", square.size, "white")
    canvas.paste(square, mask=square.getchannel("A"))
    out = io.BytesIO()
    canvas.save(out, "WEBP", quality=85)
    return out.getvalue()


def _key(ctx: WorkspaceContext, portrait_id: UUID) -> str:
    return f"{ctx.tenant_id}/{portrait_id}"


async def read(ctx: WorkspaceContext, storage: Storage, portrait_id: UUID) -> bytes:
    row = await fetch_one(
        ctx.conn,
        "select 1 from app.agent_portraits where tenant_id = %s and id = %s",
        (ctx.tenant_id, portrait_id),
    )
    if row is None:
        raise AppError(404, "portrait_not_found", "Picture not found.")
    return await storage.get(_key(ctx, portrait_id))


async def replace(
    ctx: WorkspaceContext, storage: Storage, agent_id: UUID, content: bytes, crop: Crop | None
) -> Agent:
    await agents.get(ctx, agent_id)
    picture = await run_in_threadpool(redraw, content, crop)
    portrait_id = uuid4()
    # Upload before locking, so a slow transfer never blocks the rest of the company.
    await storage.put(_key(ctx, portrait_id), picture)
    try:
        ctx = await lock_workspace(ctx, Permission.AGENTS_MANAGE)
        await entitlements.require_storage(ctx, len(picture))
        await ctx.conn.execute(
            "insert into app.agent_portraits (id, tenant_id, size_bytes, created_by)"
            " values (%s, %s, %s, %s)",
            (portrait_id, ctx.tenant_id, len(picture), ctx.user_id),
        )
        return await _set(ctx, storage, agent_id, portrait_id)
    except Exception:
        with contextlib.suppress(AppError):
            await storage.delete(_key(ctx, portrait_id))
        raise


async def remove(ctx: WorkspaceContext, storage: Storage, agent_id: UUID) -> Agent:
    ctx = await lock_workspace(ctx, Permission.AGENTS_MANAGE)
    return await _set(ctx, storage, agent_id, None)


async def _set(
    ctx: WorkspaceContext, storage: Storage, agent_id: UUID, portrait_id: UUID | None
) -> Agent:
    before = await agents.get(ctx, agent_id)
    await ctx.conn.execute(
        "update app.agents set portrait_id = %s where id = %s and tenant_id = %s",
        (portrait_id, agent_id, ctx.tenant_id),
    )
    after = await agents.finish_change(ctx, before)
    await discard_unused(ctx, storage, before.portrait_id)
    return after


async def discard_unused(ctx: WorkspaceContext, storage: Storage, portrait_id: UUID | None) -> None:
    """Copies and templates share a picture, so it goes only with its last user."""
    row = await fetch_one(
        ctx.conn,
        "delete from app.agent_portraits p where p.tenant_id = %(tenant)s and p.id = %(id)s"
        " and not exists (select from app.agents a"
        "   where a.tenant_id = p.tenant_id and a.portrait_id = p.id)"
        " and not exists (select from app.agent_templates t"
        "   where t.tenant_id = p.tenant_id and t.portrait_id = p.id) returning id",
        {"tenant": ctx.tenant_id, "id": portrait_id},
    )
    if row:
        await storage.delete(_key(ctx, row["id"]))
