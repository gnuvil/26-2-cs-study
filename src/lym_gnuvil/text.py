import unicodedata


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
