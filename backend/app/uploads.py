"""Stream a single multipart file, with independent envelope and file limits."""

import logging
from collections.abc import AsyncGenerator
from pathlib import Path

from fastapi import HTTPException, Request, UploadFile
from pydantic import BaseModel
from python_multipart.exceptions import MultipartParseError
from starlette.datastructures import UploadFile as StarletteFile
from starlette.formparsers import MultiPartException, MultiPartParser

from .detection.parser import MAX_BYTES

MAX_REQUEST = MAX_BYTES + 16 * 1024
# The multipart parser's own diagnostics can include untrusted boundary bytes.
logging.getLogger("python_multipart.multipart").disabled = True


class ScanUpload(BaseModel):
    file: UploadFile


class TooLarge(MultiPartException):
    pass


class EmailForm(MultiPartParser):
    # Starlette's max_part_size only covers non-file fields.
    spool_max_size = MAX_BYTES
    size = 0
    complete = False

    def on_part_data(self, data: bytes, start: int, end: int) -> None:
        self.size += end - start
        if self.size > MAX_BYTES:
            raise TooLarge("File too large")
        super().on_part_data(data, start, end)

    def on_end(self) -> None:
        self.complete = True


async def limited_stream(request: Request) -> AsyncGenerator[bytes, None]:
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_REQUEST:
            raise TooLarge("Request too large")
        yield chunk


async def read_upload(request: Request) -> bytes:
    """Bound the incoming stream even when the client omits Content-Length."""
    media_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if media_type != "multipart/form-data":
        raise HTTPException(415, "Expected multipart/form-data.")
    parser = EmailForm(request.headers, limited_stream(request), max_files=1, max_fields=0)
    try:
        form = await parser.parse()
    except TooLarge:
        raise HTTPException(413, "Maximum file size is 2 MiB.") from None
    except (MultiPartException, MultipartParseError, ValueError, KeyError):
        raise HTTPException(400, "Invalid multipart upload.") from None
    try:
        file = form.get("file")
        if not parser.complete or not isinstance(file, StarletteFile):
            raise HTTPException(400, "Provide one file in the file field.")
        if Path(file.filename or "").suffix.lower() not in {".txt", ".eml"}:
            raise HTTPException(415, "Expected a .txt or .eml file.")
        return await file.read(MAX_BYTES + 1)
    finally:
        await form.close()
