from collections import Counter

from database import save_document, replace_document_index
from tokenizer import tokenize

def index_document(url: str, title: str, content: str) -> int:
    """Save a document and build its term-frequency index."""
    document_id = save_document(url, title, content)
    combined_text = f"{title} {content}"
    frequencies = dict(Counter(tokenize(combined_text)))
    replace_document_index(document_id, frequencies)
    return document_id

def index_documents(documents: list[dict]) -> int:
    count = 0
    for document in documents:
        index_document(
            document.get("url", ""),
            document.get("title", "제목 없음"),
            document.get("content", "")
        )
        count += 1
    return count
