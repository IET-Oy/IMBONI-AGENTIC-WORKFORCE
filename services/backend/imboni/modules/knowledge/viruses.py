"""No file is stored before the scanner has seen it, where a scanner is set up."""

from uuid import UUID

from imboni.adapters.scanner import Scanner
from imboni.core.context import WorkspaceSession
from imboni.core.errors import AppError
from imboni.modules.audit import service as audit


def harmful() -> AppError:
    return AppError(403, "harmful_file", "A virus was found in this file, so it can't be opened.")


async def check_upload(
    scanner: Scanner | None,
    opened: WorkspaceSession,
    name: str,
    content: bytes,
    document_id: UUID | None = None,
) -> bool:
    """Whether it was checked. Raises if it is harmful, or if the scanner doesn't answer."""
    if scanner is None or not content:
        return False
    virus = await scanner.find_virus(content)
    if virus is None:
        return True
    # In a transaction of its own: the refusal that follows would undo the record.
    async with opened.open() as ctx:
        await audit.record(
            ctx,
            "document.virus_refused",
            target_type="document",
            target_id=document_id,
            target_label=name,
            details={"virus": virus},
        )
    raise AppError(
        422, "harmful_file", "A virus was found in this file. It was refused and not stored."
    )
