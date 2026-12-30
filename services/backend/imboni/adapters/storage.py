"""Private file storage in Supabase. Holds the only credential that bypasses RLS,
so nothing here takes a tenant from a request: callers check access first."""

import logging

import httpx

from imboni.core.errors import AppError

log = logging.getLogger("imboni")


class Storage:
    def __init__(self, supabase_url: str, secret_key: str, bucket: str = "documents") -> None:
        self._bucket = bucket
        self._http = httpx.AsyncClient(
            base_url=f"{supabase_url.rstrip('/')}/storage/v1/",
            headers={"apikey": secret_key, "Authorization": f"Bearer {secret_key}"},
            timeout=60,
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def _send(
        self, method: str, path: str, *, content: bytes | None = None
    ) -> httpx.Response:
        try:
            response = await self._http.request(
                method,
                path,
                content=content,
                headers={"Content-Type": "application/octet-stream"} if content else None,
            )
            if response.is_success:
                return response
            if method == "DELETE" and (
                response.status_code == 404
                or '"statusCode":"404"' in response.text.replace(" ", "")
            ):
                return response  # gone already
            log.error("file storage answered %s to %s", response.status_code, method)
        except httpx.HTTPError as exc:
            log.error("cannot reach file storage", exc_info=exc)
        raise AppError(503, "storage_unavailable", "File storage is temporarily unavailable.")

    async def put(self, key: str, content: bytes) -> None:
        await self._send("POST", f"object/{self._bucket}/{key}", content=content)

    async def get(self, key: str) -> bytes:
        return (await self._send("GET", f"object/authenticated/{self._bucket}/{key}")).content

    async def delete(self, key: str) -> None:
        await self._send("DELETE", f"object/{self._bucket}/{key}")
