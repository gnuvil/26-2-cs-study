import unicodedata


def normalize(text: str) -> str:
    """Bring text to Unicode NFC form before storing or searching.

    The same Hangul syllable can be stored two ways: "한" as one code point
    (NFC, usual on Windows/Linux/web) or as the jamo ㅎ+ㅏ+ㄴ (NFD, common in
    file names and text from macOS). They look identical but don't match each
    other in search, so everything is converted to NFC.
    """
    return unicodedata.normalize("NFC", text)
