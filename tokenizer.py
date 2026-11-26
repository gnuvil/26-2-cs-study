import re

def tokenize(text: str) -> list[str]:
    """Split Korean, English, and numeric text into lowercase tokens."""
    if not text:
        return []
    return re.findall(r"[가-힣]+|[a-zA-Z]+|[0-9]+", text.lower())
