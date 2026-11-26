# My Search Engine

Python, FastAPI, SQLite로 만든 기본 웹 검색엔진입니다.

## 주요 기능
- 같은 웹사이트 안의 HTML 페이지 크롤링
- 제목과 본문 텍스트 수집
- SQLite 문서 저장
- 역색인(Inverted Index) 생성
- TF-IDF 방식의 검색 점수 계산
- OR / AND 검색
- FastAPI JSON API 제공

## 실행 방법

### 1. 라이브러리 설치
```bash
pip install -r requirements.txt
```

### 2. 서버 실행
```bash
uvicorn main:app --reload
```

### 3. API 문서 열기
브라우저에서 `http://127.0.0.1:8000/docs` 접속

## API 사용법

### 웹사이트 크롤링
`POST /crawl`
```json
{
  "url": "https://example.com",
  "max_pages": 5
}
```

### 문서 직접 추가
`POST /documents`
```json
{
  "url": "https://example.com/sample",
  "title": "검색엔진 예시",
  "content": "검색엔진은 문서를 수집하고 색인한 뒤 검색어에 맞는 결과를 제공합니다."
}
```

### 검색
`GET /search?q=검색엔진&match=OR&limit=10`

- `match=OR`: 검색어 중 하나라도 포함된 문서
- `match=AND`: 모든 검색어를 포함한 문서
- `limit`: 반환할 최대 결과 수

## Docker 실행
```bash
docker build -t my-search-engine .
docker run --rm -p 8000:8000 my-search-engine
```

데이터베이스 파일은 처음 실행할 때 `data/search.db`에 자동 생성됩니다.
이 파일은 `.gitignore`에 포함되어 있으므로 GitHub에는 올라가지 않습니다.
