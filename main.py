from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from crawler import crawl
from database import initialize_database, count_documents
from indexer import index_documents, index_document
from search_engine import search

@asynccontextmanager
async def lifespan(app: FastAPI):
    initialize_database()
    yield

app = FastAPI(
    title="My Search Engine",
    description="Crawler + Inverted Index + TF-IDF Search",
    version="1.0.0",
    lifespan=lifespan
)

class DocumentInput(BaseModel):
    url: str = Field(min_length=1)
    title: str = Field(min_length=1)
    content: str = Field(min_length=1)

class CrawlInput(BaseModel):
    url: str = Field(min_length=1)
    max_pages: int = Field(default=10, ge=1, le=30)

@app.get("/")
def home():
    return {"message": "검색엔진 서버가 실행 중입니다."}

@app.get("/health")
def health():
    return {"status": "ok", "documents": count_documents()}

@app.post("/documents")
def add_document(document: DocumentInput):
    document_id = index_document(document.url, document.title, document.content)
    return {"message": "문서 저장 및 색인 완료", "document_id": document_id}

@app.post("/crawl")
def crawl_website(request: CrawlInput):
    try:
        documents = crawl(request.url, request.max_pages)
        indexed_count = index_documents(documents)
        return {
            "message": "크롤링 및 색인 완료",
            "crawled": len(documents),
            "indexed": indexed_count
        }
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))

@app.get("/search")
def search_documents(
    q: str = Query(min_length=1),
    match: str = Query(default="OR", pattern="^(OR|AND|or|and)$"),
    limit: int = Query(default=10, ge=1, le=100)
):
    results = search(q, limit, match)
    return {
        "query": q,
        "match": match.upper(),
        "total": len(results),
        "results": results
    }
