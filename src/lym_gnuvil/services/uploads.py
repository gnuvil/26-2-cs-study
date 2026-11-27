"""Turn an uploaded text file into a document title and content."""

from pathlib import PurePath

from lym_gnuvil.schemas import MAX_CONTENT_LENGTH, MAX_TITLE_LENGTH
from lym_gnuvil.text import decode_bytes, normalize

MAX_UPLOAD_BYTES = 1024 * 1024  # 1 MB
ALLOWED_EXTENSIONS = {".txt", ".md", ".markdown"}


class UploadError(Exception):
    def __init__(self, message: str, status_code: int):
        super().__init__(message)
        self.status_code = status_code


def parse_upload(filename: str, data: bytes, title: str | None = None) -> tuple[str, str]:
    """Return (title, content). `title` overrides the one guessed from the file."""
    # PurePath(...).name drops any directory part a client might send
    # ("../../etc/passwd" -> "passwd"); we never write the file to disk anyway.
    name = normalize(PurePath(filename or "").name)
    extension = PurePath(name).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise UploadError(f"Only {allowed} files are supported.", status_code=415)
    if len(data) > MAX_UPLOAD_BYTES:
        raise UploadError("The file is larger than 1 MB.", status_code=413)
    try:
        content = normalize(decode_bytes(data)).strip()
    except UnicodeDecodeError as exc:
        raise UploadError("Could not read the file: save it as UTF-8 text.", status_code=422) from exc
    if not content:
        raise UploadError("The file is empty.", status_code=422)

    title = normalize(title or "").strip() or _guess_title(name, extension, content)
    return title[:MAX_TITLE_LENGTH], content[:MAX_CONTENT_LENGTH]


def _guess_title(name: str, extension: str, content: str) -> str:
    if extension in (".md", ".markdown"):
        # Use the first "# Heading" of a Markdown file.
        for line in content.splitlines():
            if line.startswith("# ") and line[2:].strip():
                return line[2:].strip()
    return PurePath(name).stem or "제목 없음"
