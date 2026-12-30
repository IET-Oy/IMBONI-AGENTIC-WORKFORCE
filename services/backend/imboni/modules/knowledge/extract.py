"""Reads the text of an uploaded file. Run in a process of its own, with hard limits:
an uploaded file is not trusted, and a broken one must not take the engine down.

Usage: python -m imboni.modules.knowledge.extract <kind> <ocr languages> < file > found.json
"""

import csv
import io
import json
import os
import resource
import shutil
import subprocess
import sys
import zipfile
from collections.abc import Iterable, Iterator
from pathlib import PurePath
from typing import Any, Literal, NamedTuple, TypedDict
from xml.etree import ElementTree

KINDS = {
    ".txt": "text",
    ".md": "text",
    ".markdown": "text",
    ".json": "text",
    ".csv": "csv",
    ".pdf": "pdf",
    ".docx": "docx",
    ".xlsx": "xlsx",
    **dict.fromkeys((".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"), "image"),
}
MAX_CHARACTERS = 2_000_000
PASSAGE = 1500
# Reading a picture takes seconds a page, so a long scan is refused instead of half read.
OCR_PAGES = 40
OCR_SECONDS = 45
_FEW_CHARACTERS = 15
_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class Part(NamedTuple):
    """Text, and where in the file it stands."""

    place: str
    text: str


class Passage(TypedDict):
    place: str
    text: str


class Found(TypedDict):
    method: Literal["text", "ocr"]
    passages: list[Passage]
    # Set if the file could not be read. Shown to people.
    problem: str | None


class Unreadable(Exception):
    """The reason is shown to people."""


def kind_of(name: str) -> str | None:
    return KINDS.get(PurePath(name).suffix.lower())


# Pictures of text ----------------------------------------------------------------------


def _ocr(image: Any, languages: str) -> str:
    """Tesseract, a local program. Nothing leaves this machine."""
    program = shutil.which("tesseract")
    if program is None:
        raise Unreadable("This server can't read pictures of text.")
    picture = io.BytesIO()
    image.convert("L").save(picture, "PNG")
    try:
        done = subprocess.run(  # noqa: S603 - a fixed program; the languages are from a list
            [program, "stdin", "stdout", "-l", languages],
            input=picture.getvalue(),
            capture_output=True,
            timeout=OCR_SECONDS,
            check=True,
            env={**os.environ, "OMP_THREAD_LIMIT": "1"},
        )
    except subprocess.TimeoutExpired as exc:
        raise Unreadable("A page took too long to read.") from exc
    except subprocess.CalledProcessError as exc:
        raise Unreadable("The text in this picture couldn't be read.") from exc
    return done.stdout.decode(errors="replace").strip()


def _image(content: bytes, languages: str) -> tuple[list[Part], bool]:
    from PIL import Image, ImageOps, ImageSequence

    Image.MAX_IMAGE_PIXELS = 50_000_000
    parts = []
    with Image.open(io.BytesIO(content), formats=["PNG", "JPEG", "WEBP", "TIFF", "BMP"]) as file:
        frames = getattr(file, "n_frames", 1)
        if frames > OCR_PAGES:
            raise Unreadable(f"Scans can have up to {OCR_PAGES} pages.")
        for number, frame in enumerate(ImageSequence.Iterator(file), 1):
            text = _ocr(ImageOps.exif_transpose(frame), languages)
            parts.append(Part(f"Page {number}" if frames > 1 else "", text))
    return parts, True


# Documents ---------------------------------------------------------------------------


def _pdf(content: bytes, languages: str) -> tuple[list[Part], bool]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(content))
    if reader.is_encrypted and not reader.decrypt(""):
        raise Unreadable("This PDF is protected with a password.")
    texts: list[str] = []
    size = 0
    for page in reader.pages:
        texts.append(page.extract_text())
        size += len(texts[-1])
        if size > MAX_CHARACTERS:
            break
    # A page without text can be a scan. A page can also just be empty.
    scans = [i for i, text in enumerate(texts) if len(text.strip()) < _FEW_CHARACTERS]
    if scans and (len(scans) <= OCR_PAGES or len(scans) == len(texts)):
        if len(scans) > OCR_PAGES:
            raise Unreadable(f"Scans can have up to {OCR_PAGES} pages.")
        import pypdfium2  # type: ignore[import-untyped]

        document = pypdfium2.PdfDocument(content)
        for i in scans:
            page = document[i]
            # 200 dots an inch, but never a giant picture from a giant page.
            scale = min(200 / 72, 4000 / max(page.get_width(), page.get_height(), 1))
            read = _ocr(page.render(scale=scale).to_pil(), languages)
            texts[i] = read or texts[i]
    parts = [Part(f"Page {n}", text) for n, text in enumerate(texts, 1)]
    return parts, any(texts[i].strip() for i in scans)


def _docx(content: bytes) -> list[Part]:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        part = archive.getinfo("word/document.xml")
        if part.file_size > 50_000_000:
            raise Unreadable("This file is too large when unpacked.")
        # Our copy of expat refuses entity bombs, and this process has a memory limit.
        root = ElementTree.fromstring(archive.read(part))  # noqa: S314
    paragraphs = (
        "".join(piece.text or "" for piece in paragraph.iter(f"{_WORD}t"))
        for paragraph in root.iter(f"{_WORD}p")
    )
    return [Part("", "\n\n".join(paragraphs))]


def _table(name: str, rows: Iterable[Iterable[Any]]) -> Iterator[Part]:
    """Rows in groups. Each group repeats the first row, so a number keeps its heading."""
    heading = ""
    group: list[str] = []
    first = size = 0

    def finished(last: int) -> Part:
        place = f"{name}, rows {first}-{last}" if name else f"Rows {first}-{last}"
        return Part(place, "\n".join([heading, *group]).strip())

    number = 0
    for number, row in enumerate(rows, 1):
        cells = ["" if cell is None else " ".join(str(cell).split()) for cell in row]
        line = " | ".join(cells).strip(" |")
        if not line:
            continue
        if not heading:
            heading = line[: PASSAGE // 3]
            continue
        if group and size + len(line) > PASSAGE - len(heading):
            yield finished(number - 1)
            group, size = [], 0
        if not group:
            first = number
        group.append(line)
        size += len(line) + 1
    if group or heading:
        first = first if group else 1
        yield finished(number)


def _xlsx(content: bytes) -> list[Part]:
    from openpyxl import load_workbook

    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        if sum(part.file_size for part in archive.infolist()) > 200_000_000:
            raise Unreadable("This file is too large when unpacked.")
    # The values that Excel saved, not the formulas.
    book = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    parts: list[Part] = []
    size = 0
    for sheet in book.worksheets:
        for part in _table(sheet.title[:60], sheet.iter_rows(values_only=True)):
            parts.append(part)
            size += len(part.text)
            if size > MAX_CHARACTERS:
                return parts
    return parts


def _decode(content: bytes) -> str:
    for encoding in (
        ("utf-8-sig", "utf-16") if content[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig",)
    ):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return content.decode("cp1252", errors="replace")


def _csv(content: bytes) -> list[Part]:
    text = _decode(content)[:MAX_CHARACTERS]
    try:
        dialect: Any = csv.Sniffer().sniff(text[:5000], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return list(_table("", csv.reader(io.StringIO(text), dialect)))


# Passages --------------------------------------------------------------------------------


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


def read(kind: str, content: bytes, languages: str) -> Found:
    scanned = False
    if kind == "pdf":
        parts, scanned = _pdf(content, languages)
    elif kind == "image":
        parts, scanned = _image(content, languages)
    elif kind == "docx":
        parts = _docx(content)
    elif kind == "xlsx":
        parts = _xlsx(content)
    elif kind == "csv":
        parts = _csv(content)
    else:
        parts = [Part("", _decode(content))]
    passages: list[Passage] = []
    size = 0
    for part in parts:
        for text in split(part.text):
            passages.append({"place": part.place[:120], "text": text})
            size += len(text)
        if size > MAX_CHARACTERS:
            break
    return {
        "method": "ocr" if scanned else "text",
        "passages": passages,
        "problem": None if passages else "No text was found in this file.",
    }


def main() -> None:
    resource.setrlimit(resource.RLIMIT_AS, (3 << 29, 3 << 29))
    resource.setrlimit(resource.RLIMIT_CPU, (240, 240))
    try:
        found = read(sys.argv[1], sys.stdin.buffer.read(), sys.argv[2])
    except Unreadable as exc:
        found = {"method": "text", "passages": [], "problem": str(exc)}
    json.dump(found, sys.stdout)


if __name__ == "__main__":
    main()
