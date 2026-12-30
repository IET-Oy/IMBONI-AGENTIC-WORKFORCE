"""Copies every stored file out of Supabase, or back into it. Used by the backup scripts.

Usage: python files.py save|load <folder>    (SUPABASE_URL and SUPABASE_SECRET_KEY in the settings)
"""

import asyncio
import os
import sys
from pathlib import Path

import httpx

BUCKETS = ("documents", "portraits")
AT_ONCE = 8


async def _names(http: httpx.AsyncClient, bucket: str, prefix: str = "") -> list[str]:
    """Files under a prefix. A folder is an entry without an id."""
    found: list[str] = []
    offset = 0
    while True:
        body = {"prefix": prefix, "limit": 1000, "offset": offset, "sortBy": {"column": "name"}}
        answer = await http.post(f"object/list/{bucket}", json=body)
        answer.raise_for_status()
        entries = answer.json()
        for entry in entries:
            name = f"{prefix}/{entry['name']}" if prefix else entry["name"]
            found += [name] if entry["id"] else await _names(http, bucket, name)
        if len(entries) < 1000:
            return found
        offset += 1000


async def save(http: httpx.AsyncClient, folder: Path) -> int:
    room = asyncio.Semaphore(AT_ONCE)
    missing = 0

    async def one(bucket: str, name: str) -> None:
        nonlocal missing
        async with room:
            answer = await http.get(f"object/authenticated/{bucket}/{name}")
        if not answer.is_success:
            missing += 1
            print(f"not copied ({answer.status_code}): {bucket}/{name}", file=sys.stderr)
            return
        path = folder / bucket / name
        if not path.resolve().is_relative_to(folder.resolve()):
            raise RuntimeError(f"A name leads out of the folder: {name}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(answer.content)

    count = 0
    for bucket in BUCKETS:
        names = await _names(http, bucket)
        await asyncio.gather(*(one(bucket, name) for name in names))
        count += len(names)
    print(f"{count - missing} files copied, {missing} missing", file=sys.stderr)
    return 1 if missing else 0


async def load(http: httpx.AsyncClient, folder: Path) -> int:
    room = asyncio.Semaphore(AT_ONCE)

    async def one(path: Path) -> None:
        async with room:
            answer = await http.post(
                f"object/{path.relative_to(folder).as_posix()}",
                content=path.read_bytes(),
                headers={"Content-Type": "application/octet-stream", "x-upsert": "true"},
            )
        answer.raise_for_status()

    paths = [p for p in folder.rglob("*") if p.is_file()]
    await asyncio.gather(*(one(path) for path in paths))
    print(f"{len(paths)} files put back", file=sys.stderr)
    return 0


async def main() -> int:
    action, folder = sys.argv[1], Path(sys.argv[2])
    key = os.environ["SUPABASE_SECRET_KEY"]
    async with httpx.AsyncClient(
        base_url=f"{os.environ['SUPABASE_URL'].rstrip('/')}/storage/v1/",
        headers={"apikey": key, "Authorization": f"Bearer {key}"},
        timeout=120,
    ) as http:
        return await (save if action == "save" else load)(http, folder)


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
