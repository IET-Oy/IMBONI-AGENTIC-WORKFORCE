"""What the engine does with a file after it was uploaded: read it, then index its meaning."""

import asyncio
import json
import os
import sys
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from imboni.adapters.storage import Storage
from imboni.ai.embedding import EMBEDDERS, MOST_AT_ONCE
from imboni.core.context import Scope
from imboni.core.db import fetch_all, fetch_one
from imboni.core.errors import AppError
from imboni.modules.intelligence.connections import AI
from imboni.modules.intelligence.meaning import measure
from imboni.modules.intelligence.metering import Work
from imboni.modules.knowledge import extract, settings
from imboni.modules.knowledge.classify import suggest
from imboni.modules.knowledge.extract import Found
from imboni.modules.knowledge.service import TextStatus

EXTRACT_SECONDS = 300
_STILL_WANTED = (
    "version = %s and text_status = 'ready' and (select meaning_provider"
    " from app.knowledge_settings s where s.tenant_id = documents.tenant_id) = %s"
)


@dataclass(frozen=True)
class ReadClaim:
    """What app.engine_claim_document() hands out."""

    document_id: UUID
    tenant_id: UUID
    name: str
    version: int
    storage_key: str
    ocr_languages: list[str]


@dataclass(frozen=True)
class IndexClaim:
    """What app.engine_claim_indexing() hands out."""

    document_id: UUID
    tenant_id: UUID
    # Who uploaded it. The cost is recorded under their name.
    user_id: UUID
    version: int


class SystemSession(Protocol):
    def open(self) -> AbstractAsyncContextManager[Scope]: ...

    def settle(self) -> AbstractAsyncContextManager[Scope]: ...


def _nothing(problem: str) -> Found:
    return {"method": "text", "passages": [], "problem": problem}


async def read(storage: Storage, claim: ReadClaim) -> tuple[TextStatus, Found]:
    kind = extract.kind_of(claim.name)
    if kind is None:
        return "unsupported", _nothing("Text can't be read from this kind of file.")
    content = await storage.get(claim.storage_key)
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "imboni.modules.knowledge.extract",
        kind,
        "+".join(claim.ocr_languages),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        # None of our keys or addresses.
        env={"PATH": os.environ.get("PATH", ""), "LANG": "C.UTF-8"},
        # Its own group, so that a program it started ends with it.
        start_new_session=True,
    )
    try:
        output, _ = await asyncio.wait_for(process.communicate(content), EXTRACT_SECONDS)
    except TimeoutError:
        os.killpg(process.pid, 9)
        await process.wait()
        return "failed", _nothing("Reading this file took too long.")
    if process.returncode:
        return "failed", _nothing("This file is damaged, or isn't what its name says.")
    found: Found = json.loads(output)
    if found["problem"]:
        return "failed" if "No text" not in found["problem"] else "unsupported", found
    return "ready", found


async def save_text(scope: Scope, claim: ReadClaim, status: TextStatus, found: Found) -> None:
    """Does nothing if someone added another version in the meantime."""
    start = " ".join(p["text"] for p in found["passages"][:4])
    updated = await scope.conn.execute(
        "update app.documents set text_status = %(status)s, text_lease_until = null,"
        " text_method = %(method)s, text_error = %(problem)s,"
        " category = case when category_source = 'suggested' then %(category)s else category end"
        " where id = %(id)s and tenant_id = %(tenant)s and version = %(version)s"
        " and text_status = 'pending'",
        {
            "status": status,
            "method": found["method"] if status == "ready" else None,
            "problem": found["problem"],
            "category": suggest(claim.name, start),
            "id": claim.document_id,
            "tenant": scope.tenant_id,
            "version": claim.version,
        },
    )
    if not updated.rowcount:
        return
    async with scope.conn.cursor() as cursor:
        await cursor.executemany(
            "insert into app.document_chunks (tenant_id, document_id, position, place, content)"
            " values (%s, %s, %s, %s, %s)",
            [
                (scope.tenant_id, claim.document_id, n, p["place"], p["text"])
                for n, p in enumerate(found["passages"], 1)
            ],
        )


async def index(session: SystemSession, ai: AI, claim: IndexClaim) -> None:
    """Goes on where an earlier try stopped, so no passage is paid for twice."""
    of = (claim.tenant_id, claim.document_id)
    async with session.open() as scope:
        provider = (await settings.load(scope)).meaning_provider
        if provider is None:
            return
        model = EMBEDDERS[provider].model
        # Vectors of different models can't be compared.
        partly = await fetch_one(
            scope.conn,
            "update app.documents d set meaning_model = null, meaning_error = null"
            " from app.documents old where old.id = d.id and d.tenant_id = %s and d.id = %s"
            " returning old.meaning_model",
            of,
        )
        if partly and partly["meaning_model"]:
            await scope.conn.execute(
                "update app.document_chunks set embedding = null"
                " where tenant_id = %s and document_id = %s",
                of,
            )
    while True:
        async with session.open() as scope:
            rows = await fetch_all(
                scope.conn,
                "select position, place, content from app.document_chunks where tenant_id = %s"
                " and document_id = %s and embedding is null order by position limit %s",
                (*of, MOST_AT_ONCE),
            )
        if not rows:
            break
        try:
            found = await measure(
                session,
                ai,
                Work("index"),
                claim.user_id,
                provider,
                [r["content"] for r in rows],
                "document",
            )
        except AppError as exc:
            async with session.open() as scope:
                await scope.conn.execute(
                    "update app.documents set meaning_error = %s where tenant_id = %s and id = %s"
                    " and version = %s",
                    (exc.message[:300], *of, claim.version),
                )
            return
        async with session.open() as scope:
            # Locked, so that a new version can't come between the check and the vectors.
            same = await fetch_one(
                scope.conn,
                "update app.documents set meaning_lease_until = now() + interval '10 minutes'"  # noqa: S608
                f" where tenant_id = %s and id = %s and {_STILL_WANTED} returning id",
                (*of, claim.version, provider),
            )
            if same is None:
                return
            async with scope.conn.cursor() as cursor:
                await cursor.executemany(
                    "update app.document_chunks set embedding = %s::extensions.vector"
                    " where tenant_id = %s and document_id = %s and position = %s and content = %s",
                    [
                        (str(v), *of, r["position"], r["content"])
                        for r, v in zip(rows, found.values, strict=True)
                    ],
                )
    async with session.open() as scope:
        await scope.conn.execute(
            "update app.documents set meaning_model = %s, meaning_error = null,"  # noqa: S608
            " meaning_lease_until = null, meaning_attempts = 0"
            f" where tenant_id = %s and id = %s and {_STILL_WANTED}",
            (model, *of, claim.version, provider),
        )
