import math
from collections import defaultdict

from database import count_documents, get_postings
from tokenizer import tokenize

def search(query: str, limit: int = 10, match: str = "OR") -> list[dict]:
    """Search indexed documents using a simple TF-IDF ranking."""
    terms = list(dict.fromkeys(tokenize(query)))
    if not terms:
        return []

    total_documents = count_documents()
    if total_documents == 0:
        return []

    scores = defaultdict(float)
    matched_terms = defaultdict(set)
    document_info = {}

    for term in terms:
        postings = get_postings(term)
        document_frequency = len(postings)
        if document_frequency == 0:
            continue

        inverse_document_frequency = math.log(
            1 + total_documents / document_frequency
        )

        for row in postings:
            doc_id = row["document_id"]
            frequency = row["frequency"]
            scores[doc_id] += (1 + math.log(frequency)) * inverse_document_frequency
            matched_terms[doc_id].add(term)
            document_info[doc_id] = {
                "id": doc_id,
                "url": row["url"],
                "title": row["title"],
                "content": row["content"]
            }

    if match.upper() == "AND":
        required = set(terms)
        scores = {
            doc_id: score for doc_id, score in scores.items()
            if matched_terms[doc_id] == required
        }

    results = []
    for doc_id, score in scores.items():
        item = document_info[doc_id]
        content = item["content"]
        results.append({
            "id": item["id"],
            "title": item["title"],
            "url": item["url"],
            "score": round(score, 4),
            "snippet": content[:240]
        })

    results.sort(key=lambda item: item["score"], reverse=True)
    return results[:max(1, min(limit, 100))]
