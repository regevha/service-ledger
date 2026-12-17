"""Read page counts and assemble selected upload pages without creating reports."""

from __future__ import annotations

from io import BytesIO

from fastapi import HTTPException, UploadFile
from PIL import Image, ImageOps
from pydantic import BaseModel, Field, ValidationError
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PyPdfError
from starlette.concurrency import run_in_threadpool

from app.config import get_settings
from app.services.documents import HTML, PDF, detect_media_type
from app.services.image_size import ImageSizeError, check_image_size

MAX_SOURCES = 30
MAX_PAGES = 80
MAX_PHOTO_PIXELS = 25_000_000


class PageSelection(BaseModel):
    source: int = Field(ge=0)
    page: int = Field(ge=1)


class Composition(BaseModel):
    pages: list[PageSelection] = Field(min_length=1, max_length=MAX_PAGES)


async def load_source(file: UploadFile) -> tuple[bytes, str]:
    settings = get_settings()
    header = await file.read(1024)
    media = detect_media_type(header)
    if media == HTML:
        raise HTTPException(415, "Upload each HTML file as a separate report.")
    if not media:
        raise HTTPException(415, "Choose a PDF or photo.")
    limit = settings.max_pdf_upload_bytes if media == PDF else settings.max_image_upload_bytes
    if len(header) > limit:
        raise HTTPException(413, "This file is too large. Choose a smaller file.")
    contents = header + await file.read(limit - len(header) + 1)
    if len(contents) > limit:
        raise HTTPException(413, "This file is too large. Choose a smaller file.")
    return contents, media


def pdf_reader(data: bytes) -> PdfReader:
    try:
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted or not 1 <= len(reader.pages) <= MAX_PAGES:
            raise ValueError
        return reader
    except (PyPdfError, OSError, ValueError, TypeError, RecursionError) as exc:
        raise HTTPException(422, f"Choose an unlocked PDF with 1 to {MAX_PAGES} pages.") from exc


def source_page_count(data: bytes, media: str) -> int:
    if media == PDF:
        return len(pdf_reader(data).pages)
    check_photo(data)
    return 1


def check_photo(data: bytes) -> None:
    try:
        check_image_size(data)
        with Image.open(BytesIO(data)) as photo:
            if photo.width * photo.height > MAX_PHOTO_PIXELS:
                raise HTTPException(422, "This photo is too large to combine. Reduce its resolution and try again.")
    except ImageSizeError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise HTTPException(422, "This photo could not be read. Try a smaller JPEG.") from exc


def photo_as_pdf(data: bytes) -> bytes:
    check_photo(data)
    try:
        with Image.open(BytesIO(data)) as source:
            photo = ImageOps.exif_transpose(source).convert("RGBA")
            photo.thumbnail((2000, 2000))
            bg = Image.new("RGB", photo.size, "white")
            bg.paste(photo, mask=photo.getchannel("A"))
            output = BytesIO()
            bg.save(output, format="PDF")
            return output.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise HTTPException(422, "This photo could not be read. Try a smaller JPEG.") from exc


async def compose(sources: list[UploadFile], selection_json: str) -> bytes:
    if not 1 <= len(sources) <= MAX_SOURCES:
        raise HTTPException(422, f"Choose up to {MAX_SOURCES} source files.")
    try:
        selection = Composition.model_validate_json(selection_json)
    except ValidationError as exc:
        raise HTTPException(422, "Choose the pages for this report.") from exc
    if any(page.source >= len(sources) for page in selection.pages):
        raise HTTPException(422, "A selected source file is missing.")

    loaded: dict[int, tuple[bytes, str]] = {}
    total = 0
    limit = get_settings().max_pdf_upload_bytes
    for source in sorted({page.source for page in selection.pages}):
        contents, media = await load_source(sources[source])
        total += len(contents)
        if total > limit:
            raise HTTPException(413, "These pages exceed the PDF size limit. Split them into smaller reports.")
        loaded[source] = contents, media

    return await run_in_threadpool(assemble_pdf, loaded, selection, limit)


def assemble_pdf(sources: dict[int, tuple[bytes, str]], selection: Composition, limit: int) -> bytes:
    try:
        return _write_pdf(sources, selection, limit)
    except (PyPdfError, OSError, ValueError, TypeError, RecursionError) as exc:
        raise HTTPException(422, "The selected pages could not be combined. Try saving a fresh copy of the PDF.") from exc


def _write_pdf(sources: dict[int, tuple[bytes, str]], selection: Composition, limit: int) -> bytes:
    readers: dict[int, PdfReader] = {}
    for index, (contents, media) in sources.items():
        reader = pdf_reader(contents if media == PDF else photo_as_pdf(contents))
        if media == PDF and reader.get_fields():
            raise HTTPException(422, "This PDF contains fillable fields. Save a flattened copy before mixing or splitting its pages.")
        readers[index] = reader

    writer = PdfWriter()
    for page in selection.pages:
        pages = readers[page.source].pages
        if page.page > len(pages):
            raise HTTPException(422, "A selected page is missing.")
        # A composed report needs the page content, without annotations or actions.
        writer.add_page(pages[page.page - 1], excluded_keys=("/Annots", "/AA"))
    output = BytesIO()
    writer.write(output)
    if output.tell() > limit:
        raise HTTPException(413, "The composed PDF is too large. Split it into smaller reports.")
    return output.getvalue()
