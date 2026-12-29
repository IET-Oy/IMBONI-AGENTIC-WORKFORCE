"""Reads the text of an uploaded file. Run in a process of its own, with hard limits:
an uploaded file is not trusted, and a broken one must not take the engine down.

Usage: python -m imboni.modules.knowledge.extract <kind> < file > passages.json
"""

import io
import json
import resource
import sys
import zipfile
from pathlib import PurePath
from xml.etree import ElementTree

KINDS = {
    ".txt": "text",
    ".md": "text",
    ".csv": "text",
    ".json": "text",
    ".pdf": "pdf",
    ".docx": "docx",
}
MAX_CHARACTERS = 2_000_000
PASSAGE = 1500
_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def kind_of(name: str) -> str | None:
    return KINDS.get(PurePath(name).suffix.lower())


def read(kind: str, content: bytes) -> str:
    if kind == "pdf":
        from pypdf import PdfReader

        found, size = [], 0
        for page in PdfReader(io.BytesIO(content)).pages:
            found.append(page.extract_text())
            size += len(found[-1])
            if size > MAX_CHARACTERS:
                break
        return "\n\n".join(found)
    if kind == "docx":
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            part = archive.getinfo("word/document.xml")
            if part.file_size > 50_000_000:
                raise ValueError("too large when unpacked")
            # Our copy of expat refuses entity bombs, and this process has a memory limit.
            root = ElementTree.fromstring(archive.read(part))  # noqa: S314
        return "\n\n".join(
            "".join(piece.text or "" for piece in paragraph.iter(f"{_WORD}t"))
            for paragraph in root.iter(f"{_WORD}p")
        )
    for encoding in (
        ("utf-8-sig", "utf-16") if content[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig",)
    ):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return content.decode("cp1252", errors="replace")


def split(text: str) -> list[str]:
    """Passages of whole paragraphs where possible."""
    text = "".join(c for c in text[:MAX_CHARACTERS] if c == "\n" or c == "\t" or c.isprintable())
    passages, current = [], ""
    for paragraph in (p.strip() for p in text.split("\n\n")):
        while len(paragraph) > PASSAGE:
            cut = paragraph.rfind(" ", PASSAGE // 2, PASSAGE)
            cut = cut if cut > 0 else PASSAGE
            if current:
                passages.append(current)
                current = ""
            passages.append(paragraph[:cut].strip())
            paragraph = paragraph[cut:].strip()
        if not paragraph:
            continue
        if len(current) + len(paragraph) > PASSAGE:
            passages.append(current)
            current = paragraph
        else:
            current = f"{current}\n\n{paragraph}" if current else paragraph
    return [p for p in [*passages, current] if p]


def main() -> None:
    resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
    resource.setrlimit(resource.RLIMIT_CPU, (60, 60))
    json.dump(split(read(sys.argv[1], sys.stdin.buffer.read())), sys.stdout)


if __name__ == "__main__":
    main()
