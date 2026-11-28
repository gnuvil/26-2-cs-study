# gnuvil 프로토타입 계획서

> 상태: 초안 v0.2 (2026-11-26) — 검토하면서 같이 고쳐 나갈 문서입니다.
> 변경 이력은 맨 아래 [결정 기록](#12-결정-기록)에 있습니다.

---

## 1. 목표와 범위

### 한 줄 정의
사용자가 직접 넣거나 수집해서 **저장한 문서만** 검색하는 검색엔진.
문서 등록이 번거로우니, **키워드를 주면 웹에서 후보 문서를 모아 요약을 보여주고, 사용자가 골라서 등록**하게 한다.

### 사용 시나리오
- 개인 프로젝트. 서버(Debian 13)에 올려 **웹 브라우저로 접속해 몇 번 써 보고**, 이후엔 포트폴리오용 저장소로 남긴다.
- 주 사용 언어는 **한국어 문서 + 한국어 검색**이고, 외래어·영어 단어 검색도 되어야 한다.

### 프로토타입에 넣는 것 (핵심 3가지 + 최소 보호)
| # | 기능 | 설명 |
|---|------|------|
| F1 | 문서 등록 | 직접 입력(제목+본문), `.txt`/`.md` 파일 업로드, URL 하나 등록 |
| F2 | 검색 | 키워드로 저장된 문서 검색, 관련도 순 정렬, 매칭 부분 하이라이트 |
| F3 | 키워드 수집 | 키워드 → 웹 후보 수집 → 요약 미리보기 → 선택한 것만 등록 |
| F4 | 관리자 보호 | **검색은 누구나**, 등록·삭제·수집은 **관리자 비밀번호 하나**로 보호 (2-6절 참고) |

### 이번에는 안 하는 것 (나중에)
- 회원가입/여러 사용자 계정
- PDF·Word 업로드, 이미지 검색
- 의미 기반 검색(벡터/임베딩), LLM 요약
- 외래어 ↔ 영어 자동 연결(예: `파이썬` ↔ `Python`) — 2-4절 참고
- React 같은 프론트엔드 프레임워크
- 서버 여러 대, 대용량 처리

> 💡 범위를 좁게 잡는 이유: 프로토타입의 목적은 "끝까지 한 번 돌아가는 것"을 보는 것입니다. 기능을 덜 넣고 빨리 완성한 뒤 늘리는 편이 배우기에도 훨씬 좋습니다.

---

## 2. 아이디어 검토 — 짚고 넘어갈 문제점

### 2-1. "키워드로 크롤링"은 사실 두 단계입니다 ⚠️
크롤러는 **URL이 있어야** 시작할 수 있습니다. 키워드만으로는 어디를 긁을지 모릅니다.
그래서 실제 흐름은:

1. **검색 API**에 키워드를 보내 → 관련 URL 목록을 받는다
2. 그 URL들의 페이지를 **가져와서(fetch)** 본문을 뽑는다

**구글/네이버 검색 결과 페이지를 직접 긁는 방식은 쓰면 안 됩니다.** 이용약관 위반이고, 금방 차단(캡차, IP 차단)됩니다. 대신 공식 API를 씁니다.

**결정:** 코드에서 "검색 공급자(provider)"를 바꿔 끼울 수 있게 만들고, **Wikipedia(한국어판 `ko.wikipedia.org`)로 먼저** 전체 흐름을 완성한다. 네이버 등은 그다음.

> Wikipedia API 사용 규칙: 요청에 **나를 알아볼 수 있는 User-Agent**(예: `gnuvil/0.1 (개인 학습 프로젝트)`)를 넣어야 합니다. 넣지 않으면 차단될 수 있습니다.
> Wikipedia는 API가 본문을 직접 주기 때문에 HTML 본문 추출(`trafilatura`)이 필요 없습니다. 본문 추출은 M3의 "URL 등록"에서 따로 배웁니다.

### 2-2. 크롤링 예절과 저작권
- `robots.txt`를 확인하고, 금지된 곳은 가져오지 않는다.
- 한 사이트에 요청을 몰아 보내지 않는다(요청 사이 간격, 동시 요청 수 제한, 타임아웃).
- 서버에 공개로 올리므로, 남의 글 **전문을 그대로 보여주는 화면은 만들지 않는다.** 검색 결과에는 **짧은 발췌 + 원문 링크**만 보여준다.
- Wikipedia 글은 CC BY-SA 라이선스이므로 출처(원문 URL)를 함께 표시하면 됩니다.

### 2-3. "핵심 정보 보여주기"는 생각보다 어렵습니다
웹 페이지에는 메뉴, 광고, 댓글이 섞여 있어서 **본문만 뽑는 것**부터가 일입니다.
- 본문 추출: `trafilatura` 라이브러리 사용 (이 분야 표준급)
- 요약: 프로토타입에서는 **메타 설명(description) 또는 본문 앞 2~3문장**으로 충분
- LLM 요약은 품질은 좋지만 비용·키 관리가 생기므로 나중 단계로

### 2-4. 한국어 + 영어 검색 ⚠️ (중요)
SQLite의 전문 검색(FTS5)은 기본적으로 **띄어쓰기 단위**로 단어를 나눕니다.
그러면 문서에 `검색엔진은`이라고 써 있을 때 `검색엔진`으로 검색해도 **안 걸립니다.** (조사가 붙어서)

| 방법 | 설명 | 판단 |
|------|------|------|
| **trigram 토크나이저** | 글자 3개씩 잘라서 색인 → 부분 문자열 검색 가능. 한국어·영어 모두 동작, 영어 대소문자 구분 없음 | ✅ 프로토타입 채택. 설정 한 줄 |
| 형태소 분석기 (`kiwipiepy`) | `검색엔진은` → `검색엔진` + `은`으로 분석 | 한국어 품질 최고, 복잡도↑ → 프로토타입 이후 1순위 개선 |

trigram의 약점: **3글자 미만 검색어(예: `검색`, `AI`, `DB`)는 색인으로 못 찾습니다.**
→ 2글자 이하일 때는 `LIKE '%검색%'`로 대체 검색(느리지만 프로토타입 규모에선 문제없음).
한국어는 2글자 단어가 아주 많아서 **이 대체 검색은 꼭 필요합니다.**

**외래어 문제 (짚을 점):** "외래어가 많으니 영어도 검색되어야 한다"는 두 가지 뜻일 수 있습니다.
1. `Python`으로 검색하면 `Python`이 들어간 문서가 나온다 → ✅ trigram으로 **된다**
2. `파이썬`으로 검색하면 `Python`만 쓴 문서도 나온다 → ❌ **안 된다.** 글자가 완전히 다르기 때문입니다.

2번은 검색엔진 업계에서도 "동의어 사전"으로 푸는 별도 문제입니다. 프로토타입에서는 1번만 하고, 2번은 나중에 **동의어 테이블**(`파이썬 = python`)을 만들어 검색어를 넓히는 방식으로 추가하는 걸 제안합니다.

### 2-5. 수집은 느립니다 → "작업(job)" 방식으로
페이지 10개를 가져오면 10~30초 걸릴 수 있습니다. 그동안 HTTP 요청을 붙잡고 있으면 안 되므로:
1. `POST /collect` → 바로 `job_id` 돌려줌
2. 서버가 뒤에서(background) 수집
3. 화면은 `GET /collect/{job_id}`로 진행 상황을 주기적으로 확인

프로토타입에서는 FastAPI의 `BackgroundTasks`로 충분합니다. (Celery/Redis 같은 큐는 과함)

### 2-6. 서버에 공개로 올릴 때의 보안 ⚠️ (새로 추가)
"적극적으로 쓰게 할 건 아니다"라고 해도, **인터넷에 열린 서버는 자동화된 봇이 금방 찾아옵니다.** 최소한 아래 두 가지는 프로토타입에도 넣어야 합니다.

1. **아무나 등록·수집을 못 하게:** 로그인이 없으면 누구나 문서를 쓰레기로 채우거나, 수집을 계속 돌려서 내 서버가 남의 사이트에 요청을 퍼붓게 만들 수 있습니다.
   → 회원가입 없이 **관리자 비밀번호 하나**(환경변수로 설정)만 두고, 등록·삭제·수집에만 요구합니다. 검색은 공개.
2. **SSRF 차단:** "URL 등록" 기능에 누군가 `http://localhost:...`나 사설망 주소(`192.168.x.x`, `10.x.x.x` 등)를 넣으면, **내 서버가 대신 내부망을 들여다보는** 공격(SSRF)이 됩니다.
   → URL을 가져오기 전에 주소가 사설/내부 IP면 거부하고, `http`/`https`만 허용하고, 리다이렉트 횟수와 응답 크기를 제한합니다.

또, 저장소를 공개로 남길 계획이므로 **비밀번호·API 키는 절대 코드나 git에 넣지 않고** `.env` 파일(git 제외)로만 관리합니다.

---

## 3. 현재 저장소 정리 (M0에서 할 일)

| 항목 | 결정 | 할 일 |
|------|------|-------|
| 파이썬 버전 | **3.14** | `Dockerfile`의 `python:3.12-slim` → `python:3.14-slim` |
| 의존성 관리 | **`pyproject.toml` + `uv.lock`만** | `requirements.txt` 삭제, 도커에서도 `uv sync --locked`로 설치. `fastapi` → `fastapi[standard]` (서버 실행기 uvicorn 포함) |
| 코드 위치 | **`src/`** | 실제 코드는 `src/lym_gnuvil/` 패키지 안에 둔다. `app/`은 사용자가 삭제 |
| `.dockerignore` | 없음 | 추가 (`.venv`, `data/`, `.env`, `.git` 제외) |
| `.gitignore` | DB·비밀값 제외 안 됨 | `data/`, `.env` 추가 |

> 💡 **src 레이아웃 참고:** `src/`는 폴더일 뿐이고, 파이썬이 import하는 단위는 그 안의 **패키지** `lym_gnuvil`입니다.
> 그래서 앱 실행 경로가 `app.main:app` → **`lym_gnuvil.main:app`** 으로 바뀝니다.
> src 레이아웃에서는 패키지가 "설치"되어야 import가 되는데, `uv sync`가 이걸 자동으로 해줍니다. (`pyproject.toml`의 `[build-system]` 부분은 이 설치에 필요하니 **지우면 안 됩니다.**)

> 참고: 3.14는 비교적 새 버전이라 드물게 라이브러리가 아직 지원하지 않을 수 있습니다. 설치가 실패하면 그때 3.13으로 내리는 걸 검토합니다.

---

## 4. 기술 스택

| 영역 | 선택 | 이유 |
|------|------|------|
| 언어/패키지 관리 | Python 3.14 + **uv** | lock 파일로 로컬·서버 환경을 똑같이 재현 |
| 웹 프레임워크 | **FastAPI** | 자동 API 문서(`/docs`), 타입 기반 검증 |
| DB | **SQLite** + **FTS5**(trigram) | 파일 하나, 설치 불필요, 전문 검색 내장 |
| DB 접근 | 파이썬 내장 `sqlite3` + 직접 SQL | FTS5는 ORM과 잘 안 맞음. SQL을 직접 배우는 것도 이득 |
| HTTP 요청 | `httpx` | 비동기 지원, 타임아웃 설정 쉬움 |
| 본문 추출 | `trafilatura` | 웹 페이지에서 본문·제목·날짜 추출 |
| 화면 | **Jinja2 템플릿 + htmx** (4-1절 B안) | 파이썬+HTML만으로 부분 갱신까지. JS 직접 작성 거의 없음 |
| 테스트 | `pytest` + FastAPI `TestClient` | |
| 배포 | **Docker** + `docker compose` | DB 파일은 **볼륨**에 저장 |

> ⚠️ 도커 + SQLite 주의: 컨테이너 안에 DB 파일을 두면 **컨테이너를 다시 만들 때 데이터가 사라집니다.** 반드시 볼륨으로 빼야 합니다.
> M0에서는 **이름 있는 볼륨**(`gnuvil-data` → 컨테이너의 `/code/data`)을 쓰기로 했습니다. 폴더를 직접 연결하는 방식(`./data:/code/data`)은 컨테이너 안 사용자와 서버 계정의 권한이 달라서 "쓰기 권한 없음" 오류가 자주 납니다. 이름 있는 볼륨은 도커가 권한을 맞춰 주고, `docker compose down`이나 이미지를 다시 빌드해도 데이터가 남습니다. (`down -v`를 하면 지워지니 주의하세요.)

### 4-1. 화면 방식 선택지

**먼저 개념부터:** 웹 화면을 만드는 방식은 크게 "**누가 HTML을 완성하느냐**"로 나뉩니다.
- **서버 렌더링:** 서버(파이썬)가 데이터를 넣은 **완성된 HTML 페이지**를 만들어서 보냅니다. 브라우저는 받은 걸 그냥 보여줍니다. 버튼을 누르면 페이지 전체가 새로 옵니다. (옛날 게시판 방식)
- **클라이언트 렌더링:** 서버는 **데이터(JSON)만** 보내고, 브라우저에서 돌아가는 JavaScript가 그걸로 화면을 그립니다.

| | A. Jinja2만 | B. Jinja2 + htmx | C. HTML + 순수 JavaScript |
|---|---|---|---|
| 방식 | 서버 렌더링 | 서버 렌더링 + 부분 갱신 | 클라이언트 렌더링 |
| 작성하는 것 | 파이썬 + HTML | 파이썬 + HTML(+속성 몇 개) | 파이썬(JSON API) + HTML + JS |
| JavaScript | 안 씀 | 직접 안 씀 (htmx가 대신) | 직접 많이 씀 |
| 화면 반응 | 누를 때마다 페이지 새로고침 | 바뀌는 부분만 갱신 | 바뀌는 부분만 갱신 |
| 수집 진행상황 보기 | 새로고침 버튼 or 자동 새로고침 | `hx-trigger="every 2s"` 한 줄 | `setInterval` + fetch 코드 |
| 배울 것 | HTML, 폼, 템플릿 | A + htmx 속성 5~6개 | HTML, JS, DOM, 비동기 |
| 코드량 | 적음 | 적음 | 많음 |

**추천: B.** A와 거의 같은 난이도인데, "수집 후보 목록이 자동으로 채워지는" 부분이 훨씬 자연스럽습니다. A로 시작해서 나중에 htmx 속성만 추가하는 것도 가능합니다(A→B는 쉬움).
C는 프론트엔드 개념을 배우고 싶을 때 의미가 있지만, 이번 프로젝트의 핵심(검색·수집)에서 시간을 빼앗습니다.

**결정: B (Jinja2 + htmx).** htmx는 파일 하나(`htmx.min.js`)라서 외부 CDN에 의존하지 않고 `static/` 폴더에 넣어 직접 제공합니다.

> M1~M4는 `/docs`(Swagger, FastAPI가 자동으로 만들어 주는 API 테스트 화면)로 먼저 테스트하고, 화면은 M5에서 만듭니다.

---

## 5. 시스템 구조

```
 [브라우저]  ──(서버 주소:포트)──▶  Debian 13 서버의 Docker 컨테이너
        │
        ▼
 ┌──────────────── FastAPI (lym_gnuvil) ─────────────┐
 │ routers/                                          │
 │   pages.py  documents.py  search.py  collect.py   │
 │        │            │            │                │
 │ services/           │            │                │
 │   documents   ◀─────┘     collector ──────────────┼──▶ 검색 API (ko.wikipedia.org)
 │        │                    │  │                  │
 │        │                 fetcher ─────────────────┼──▶ 각 웹 페이지 (httpx, SSRF 차단)
 │        │                    │                     │
 │        │                 extractor (trafilatura)  │
 │        ▼                    ▼                     │
 │   db.py (sqlite3)  ◀────────┘                     │
 └────────┼──────────────────────────────────────────┘
          ▼
     data/gnuvil.db   (도커 볼륨)
```

### 수집(F3) 흐름
```
관리자: 키워드 "양자컴퓨터" 입력
  → POST /collect            : job 생성(status=running), job_id 즉시 반환
  → [백그라운드]
       1) 검색 API로 후보 10개 받기
       2) 각 후보의 본문 가져오기 (Wikipedia는 API로, 일반 웹은 fetch+추출)
       3) 요약(앞 2~3문장) 만들기
       4) candidates 테이블에 저장 (status=pending)
       5) job status=done
  → GET /collect/{job_id}    : 진행상황 + 후보 목록(제목, 요약, URL)
  → 관리자가 체크박스로 선택
  → POST /collect/{job_id}/accept  {candidate_ids:[...]}
       : 선택된 후보 → documents로 복사 → 검색 색인에 반영
```

---

## 6. 데이터 모델 (SQLite)

```sql
-- 저장된 문서 (검색 대상)
CREATE TABLE documents (
    id          INTEGER PRIMARY KEY,
    title       TEXT NOT NULL,
    content     TEXT NOT NULL,
    source_type TEXT NOT NULL CHECK (source_type IN ('manual','upload','url','collect')),
    source_url  TEXT UNIQUE,           -- 같은 URL 중복 등록 방지
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 전문 검색 색인 (documents 내용을 참조하는 "외부 콘텐츠" 방식)
CREATE VIRTUAL TABLE documents_fts USING fts5(
    title, content,
    content='documents', content_rowid='id',
    tokenize='trigram'
);
-- + documents에 INSERT/UPDATE/DELETE 시 색인을 자동 갱신하는 트리거 3개

-- 수집 작업
CREATE TABLE collect_jobs (
    id         INTEGER PRIMARY KEY,
    keyword    TEXT NOT NULL,
    provider   TEXT NOT NULL,          -- 'wikipedia' (이후 'naver' 등)
    status     TEXT NOT NULL,          -- 'running' | 'done' | 'failed'
    error      TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 수집된 후보 (사용자가 고르기 전 대기실)
CREATE TABLE candidates (
    id       INTEGER PRIMARY KEY,
    job_id   INTEGER NOT NULL REFERENCES collect_jobs(id),
    url      TEXT NOT NULL,
    title    TEXT,
    summary  TEXT,
    content  TEXT,
    status   TEXT NOT NULL DEFAULT 'pending'  -- 'pending' | 'accepted' | 'rejected' | 'failed'
);
```

설계 포인트
- **후보와 문서를 분리**: 고르지 않은 쓰레기 데이터가 검색 결과에 섞이지 않음
- `source_url UNIQUE`로 **중복 등록 방지**
- SQLite는 **WAL 모드**로 켜기 (백그라운드 수집 중에도 검색이 막히지 않게)

---

## 7. API 설계

🔒 = 관리자 비밀번호 필요

| 메서드 | 경로 | 하는 일 |
|--------|------|---------|
| `POST` 🔒 | `/documents` | 직접 입력 등록 `{title, content}` |
| `POST` 🔒 | `/documents/upload` | `.txt`/`.md` 업로드 (크기 제한 예: 1MB) |
| `POST` 🔒 | `/documents/from-url` | URL 하나 가져와서 등록 (SSRF 차단) |
| `GET` | `/documents` | 목록 (페이지네이션) |
| `GET` | `/documents/{id}` | 상세 (발췌 + 원문 링크) |
| `DELETE` 🔒 | `/documents/{id}` | 삭제 |
| `GET` | `/search?q=...&limit=10&offset=0` | 검색 (BM25 정렬, `snippet()`으로 하이라이트) |
| `POST` 🔒 | `/collect` | 수집 시작 `{keyword, provider, max_results}` → `job_id` |
| `GET` 🔒 | `/collect/{job_id}` | 상태 + 후보 목록 |
| `POST` 🔒 | `/collect/{job_id}/accept` | 선택한 후보 등록 `{candidate_ids}` |
| `GET` | `/health` | 헬스체크 (도커용) |

검색 응답 예시
```json
{
  "query": "양자",
  "total": 3,
  "results": [
    {"id": 12, "title": "양자컴퓨터", "snippet": "…<mark>양자</mark> 비트는…", "source_url": "https://ko.wikipedia.org/wiki/..."}
  ]
}
```

---

## 8. 폴더 구조 (목표)

```
lym_gnuvil/
├── src/
│   └── lym_gnuvil/            # 파이썬 패키지 (import lym_gnuvil)
│       ├── __init__.py
│       ├── main.py            # FastAPI 앱 생성, 라우터 등록, 시작 시 DB 초기화
│       ├── config.py          # 설정 (DB 경로, 관리자 비밀번호 등 — 환경변수에서 읽기)
│       ├── db.py              # 연결, 스키마 생성
│       ├── schemas.py         # Pydantic 요청/응답 모델
│       ├── security.py        # 관리자 인증
│       ├── routers/
│       │   ├── pages.py       # 화면(HTML) — M5
│       │   ├── documents.py
│       │   ├── search.py
│       │   └── collect.py
│       ├── services/
│       │   ├── documents.py   # 문서 저장/조회 로직
│       │   ├── search.py      # FTS 쿼리 + 짧은 검색어 대체 처리
│       │   ├── fetcher.py     # httpx + robots.txt + SSRF 차단 + 타임아웃
│       │   ├── extractor.py   # trafilatura 본문 추출, 요약
│       │   └── providers/     # 검색 공급자 (바꿔 끼우기)
│       │       ├── base.py
│       │       └── wikipedia.py
│       ├── templates/         # Jinja2 HTML 템플릿 — M5
│       └── static/            # htmx.min.js, CSS — M5
├── tests/
├── data/                      # 로컬 개발용 SQLite 파일 (git·도커 이미지 제외)
├── docs/PLAN.md
├── Dockerfile
├── docker-compose.yml
├── .dockerignore
├── .env.example               # 설정 예시 (진짜 .env는 git에 올리지 않기!)
├── pyproject.toml
└── uv.lock
```

> 💡 `routers`(HTTP 입출력)와 `services`(실제 로직)를 나누는 이유: 로직을 HTTP 없이 테스트할 수 있고, 나중에 화면·API가 바뀌어도 로직은 그대로 둘 수 있습니다.

---

## 9. 배포 환경과 방식

### 서버
- OS: Debian 13 / Docker + Docker Compose 사용 가능 / 관리자 권한 있음
- 접속: Apache Guacamole(브라우저로 서버 화면에 원격 접속), 계정 `csdev`

### 짚을 점: Guacamole 접속 ≠ 웹사이트 공개 ⚠️
Guacamole은 **내가 서버 화면을 원격으로 조작하는 통로**입니다. 다른 사람이 내 검색엔진 웹사이트에 접속하려면 별개로 **서버의 포트(예: 8000)가 외부에서 접근 가능해야** 합니다.
- 서버에 공인 IP나 도메인이 있고, 방화벽/보안그룹에서 포트가 열려 있나요?
- 아니면 이 서버는 Guacamole을 통해서만 들어갈 수 있는 내부망 서버인가요? (학교·회사 개발 서버는 이런 경우가 많습니다)

후자라면 웹사이트는 **Guacamole 화면 안의 브라우저에서만** 볼 수 있습니다. "서버에서 작동 확인 후 저장소로 남기기"라는 목표에는 이걸로도 충분하지만, 남에게 링크를 주고 보여주기는 어렵습니다. → **서버 관리 측에 확인이 필요합니다** (10절).

### 작업 흐름 (제안)
Guacamole 화면에서 직접 코드를 짜면 입력 지연·복사 붙여넣기 문제로 불편합니다. 그래서:
1. **개발은 지금 PC(WSL)에서** 하고 GitHub에 push
2. 서버에서는 `git pull` → `docker compose up -d --build` 만 실행
3. DB 파일은 도커 볼륨 `gnuvil-data`에 남으므로, 다시 배포해도 데이터 유지

### 공개될 경우 추가할 것 (M7)
- 포트 매핑 확인 (`8000:8000` 또는 80번)
- HTTPS: 관리자 비밀번호가 오가므로, 공개 주소라면 HTTPS가 바람직합니다. 도메인이 있으면 Caddy를 앞에 두면 자동으로 인증서가 붙습니다. 도메인이 없으면 프로토타입에선 HTTP로 두되 그 한계를 문서에 적습니다.
- 컨테이너 자동 재시작 (`restart: unless-stopped`)

---

## 10. 마일스톤

각 단계는 "끝나면 눈으로 확인할 수 있는 것"이 있도록 나눴습니다. 한 단계씩 같이 진행합니다.

| 단계 | 내용 | 완료 기준 | 배울 것 |
|------|------|-----------|---------|
| **M0** 환경 정리 ✅ | 3절 정리, `src/lym_gnuvil` 구조, Dockerfile(uv), compose, `/health` | 로컬 `uv run fastapi dev src/lym_gnuvil/main.py`로 서버 뜸, `docker compose up`으로도 뜸 | uv, 패키지 구조, 도커 기초 |
| **M1** 문서 저장 ✅ | SQLite 스키마, 문서 CRUD API, 관리자 비밀번호 | `/docs`에서 문서 등록·조회·삭제, 비밀번호 없으면 등록 거부 | SQL, FastAPI 라우터, Pydantic, 인증 기초 |
| **M2** 검색 ✅ | FTS5 trigram, 트리거, BM25, 하이라이트, 짧은 검색어 대체 | 한·영 섞인 문서 10개 넣고 `검색`, `검색엔진`, `AI`, `python` 모두 찾아짐 | 전문 검색 원리, 역색인 |
| **M3** 업로드·URL 등록 ✅ | 파일 업로드, URL fetch + 본문추출 + SSRF 차단 | 블로그 URL은 본문만 깔끔히 저장, `http://localhost`는 거부 | httpx, 파일 처리, 보안 기초 |
| **M4** 키워드 수집 ✅ | provider 구조, Wikipedia, job/후보, accept | 키워드 → 후보 목록 → 선택 → 검색됨 | 백그라운드 작업, 외부 API, 인터페이스 설계 |
| **M5** 화면 ✅ | 검색, 결과, 문서 등록, 수집 후보 선택 화면 (Jinja2 + htmx) | 브라우저만으로 전 기능 사용 | HTML, Jinja2 템플릿, htmx |
| **M6** 서버 배포 | Debian 서버에 배포, 볼륨, 재시작 정책, 접속 확인 | 서버 주소로 접속해 검색·수집 동작 | 실제 배포, 운영 기초 |
| **M7** 마무리 | README(실행 방법, 스크린샷, 한계), 테스트 정리 | 처음 보는 사람이 README만 보고 실행 가능 | 문서화 |

> v0.1 대비 변경: 네이버 provider 단계는 프로토타입 범위에서 빼서 "이후 아이디어"로 옮겼습니다. Wikipedia만으로 흐름이 완성되고, 몇 번 써 보고 저장소로 남길 계획이라면 우선순위가 낮습니다.

테스트는 M1부터 각 단계마다 조금씩 같이 씁니다 (몰아서 쓰면 안 쓰게 됩니다).

---

## 11. 남은 결정 / 확인 사항

1. **서버 외부 접속 여부** (9절): 서버 주소·열린 포트가 있는지 서버 관리 측에 확인. M6 전까지만 알면 됩니다.

---

## 12. 결정 기록

| 날짜 | 결정 |
|------|------|
| 2026-11-26 | Python 3.14, 의존성은 `pyproject.toml`(+`uv.lock`)로만 관리 |
| 2026-11-26 | 코드는 `src/lym_gnuvil/`에서 관리, `app/` 제거 |
| 2026-11-26 | 검색 공급자는 Wikipedia(한국어판) 먼저 |
| 2026-11-26 | 한국어 문서·검색이 주, 영어 단어 검색도 지원 (외래어↔영어 연결은 이후) |
| 2026-11-26 | Debian 13 서버에 Docker로 배포, 가볍게 써 보고 저장소로 보관 → 최소 보호(관리자 비밀번호, SSRF 차단) 포함 |
| 2026-11-26 | 화면은 Jinja2 + htmx (서버 렌더링 + 부분 갱신) |
| 2026-11-26 | M0 완료. DB 저장 위치는 이름 있는 도커 볼륨 `gnuvil-data`, 컨테이너는 root가 아닌 `app` 사용자로 실행 |
| 2026-11-27 | M1 완료. 관리자 인증은 HTTP Basic(아이디 `admin`, 비밀번호는 `GNUVIL_ADMIN_PASSWORD`). 비밀번호 미설정·빈 값이면 쓰기 전부 거부(503). 설정은 pydantic-settings로 환경변수/`.env`에서 읽음 |
| 2026-11-27 | M2 완료. 검색어는 띄어쓰기 단위 AND. 3글자 이상은 FTS5 trigram + BM25(제목 가중치 5배), 2글자 이하는 LIKE 대체. 저장·검색 시 유니코드 NFC 정규화(macOS 자모 분리 대비). 하이라이트(snippet)는 FTS 내장 `snippet()` 대신 파이썬에서 생성: 문서 내용을 먼저 HTML 이스케이프한 뒤 `<mark>`만 추가(XSS 방지) |
| 2026-11-27 | M3 완료. 업로드는 .txt/.md/.markdown, 1MB, UTF-8→CP949 순으로 해석. URL 등록은 http/https·포트 80/443만, 모든 리다이렉트 단계에서 공인 IP인지 검사(SSRF), 5MB·10초 제한, robots.txt 준수(RFC 9309: 4xx는 허용, 5xx·접속 실패는 금지). 본문 50자 미만이면 거부(JS로 그리는 페이지 대비). 중복 판단은 # 제거한 URL과 리다이렉트 후 최종 URL 둘 다. 알려진 한계: DNS rebinding 미대응 |
| 2026-11-28 | M4 완료. 위키백과는 공식 API 사용(검색 1회 + 문서별 본문 1회씩 순차 호출, 0.2초 간격, API라 robots.txt 대신 API 이용 규칙 적용). 동음이의어 문서 제외. 요약은 도입부 앞 3문장(최대 300자). 수집 작업은 한 번에 1개만(BEGIN IMMEDIATE로 동시 요청 방지), 재시작 시 실행 중이던 작업은 failed 처리. 후보 상태는 pending/accepted 두 가지(계획의 rejected는 불필요해서 뺌). 공개 검색에 남의 글 전문이 노출되는 문제는 M5 화면에서 처리 |
| 2026-11-28 | M5 완료. 화면은 공개(`/`, `/doc/{id}`, `/ui/search`)와 관리(`/admin/...`)로 나눔: HTTP Basic은 로그인한 경로 아래에만 비밀번호를 자동 재전송하므로 관리 기능을 전부 `/admin/` 아래에 둠. htmx 2.0.11을 npm 무결성 해시 확인 후 `static/`에 포함(0BSD). 공개 범위: 직접 입력·업로드·위키백과는 전문, 그 외 웹 글은 300자 발췌 + 원문 링크(관리자는 전문, API도 동일). CSRF 방지 미들웨어(Sec-Fetch-Site/Origin 확인, 다른 사이트의 쓰기 요청 거부). 에러 메시지 한국어화, HTTP 상태별 안내. 네이버 블로그는 m.blog.naver.com으로 자동 변환. 등록 로직을 services/registration.py로 모아 API와 화면이 공유. 날짜는 한국 시간으로 표시 |
| 2026-11-28 | 버그 수정: 키워드 수집이 위키백과 HTTP 429로 실패. 원인은 2026년 도입된 위키미디어 요청 한도(연락처 없는 User-Agent는 분당 10회)인데 수집 1번에 요청 11번을 보냈기 때문. 수정: ① `GNUVIL_CONTACT` 설정을 User-Agent에 포함(분당 200회) ② 수집은 검색 1회로 후보·요약만, 본문은 저장(accept) 시 고른 문서만 가져옴 ③ Retry-After 존중(5초 이하면 한 번 기다렸다 재시도, 길면 'N초 뒤 다시' 안내), 연락처 없으면 요청 간격 6.5초 ④ 저장 중 한도에 걸리면 저장된 것은 유지하고 나머지는 rate_limited로 건너뜀 |

---

## 13. 프로토타입 이후 아이디어 (참고)

- 형태소 분석기(kiwipiepy) 기반 한국어 색인
- 동의어 사전 (`파이썬` ↔ `Python`)
- 네이버 검색 API provider (블로그·뉴스·웹문서)
- 임베딩 기반 의미 검색 (SQLite 확장 `sqlite-vec`) + 키워드 검색 혼합
- LLM으로 후보 요약·태그 자동 생성
- PDF 업로드, 태그/폴더, 사용자 계정
- 주기적 재수집(같은 키워드로 새 글 모으기)
