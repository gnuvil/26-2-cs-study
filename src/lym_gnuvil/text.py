import re
import unicodedata

# A sentence ends at . ! ? (or the Korean full stop 。) followed by whitespace.
_SENTENCE_END = re.compile(r"(?<=[.!?。])\s+")


def normalize(text: str) -> str:
    """Bring text to Unicode NFC form before storing or searching.

    The same Hangul syllable can be stored two ways: "한" as one code point
    (NFC, usual on Windows/Linux/web) or as the jamo ㅎ+ㅏ+ㄴ (NFD, common in
    file names and text from macOS). They look identical but don't match each
    other in search, so everything is converted to NFC.
    """
    return unicodedata.normalize("NFC", text)


def decode_bytes(data: bytes) -> str:
    """Turn raw bytes from a file or web page into text.

    Tries UTF-8 first (with or without the BOM some editors add), then CP949,
    the Korean encoding still common in Windows Notepad files and older Korean
    sites (it's a superset of EUC-KR). Raises UnicodeDecodeError if neither fits.
    """
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp949")


def summarize(text: str, max_sentences: int = 3, max_chars: int = 300) -> str:
    """The first few sentences of `text`, at most `max_chars` long.

    Deliberately simple: no AI, just "the opening of an article usually says
    what it is about". Good enough to decide whether a page is worth keeping.
    """
    flat = " ".join(text.split())  # one line, single spaces
    sentences = _SENTENCE_END.split(flat)
    summary = ""
    for sentence in sentences[:max_sentences]:
        candidate = f"{summary} {sentence}".strip()
        if len(candidate) > max_chars:
            break
        summary = candidate
    if not summary:  # the first sentence alone is too long: cut it
        summary = flat[: max_chars - 1].rstrip() + "…" if len(flat) > max_chars else flat
    return summary
