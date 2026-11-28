# gnuvil

저장한 문서만 검색하는 개인용 검색엔진 (FastAPI + SQLite + Docker).
계획과 진행 상황은 [docs/PLAN.md](docs/PLAN.md)를 보세요.

## 설정

```bash
cp .env.example .env   # 그다음 .env 안의 GNUVIL_ADMIN_PASSWORD 를 채우기
```

- 등록·삭제는 관리자만 가능합니다. 아이디는 `admin`, 비밀번호는 `GNUVIL_ADMIN_PASSWORD`.
- `GNUVIL_CONTACT` 에 연락처(이메일 또는 저장소 URL)를 넣는 것을 권장합니다. 요청의 User-Agent에 포함되어,
  위키백과 API 한도가 분당 10회 → 200회로 늘어납니다. (웹 페이지를 가져올 때도 같은 User-Agent가 쓰이므로
  해당 사이트의 서버 로그에 남습니다.)
- 비밀번호를 비워 두면 등록·삭제가 모두 막힙니다(조회는 가능).

## 로컬 개발

```bash
uv sync                                   # 의존성 설치 (.venv 생성)
uv run fastapi dev src/lym_gnuvil/main.py # 개발 서버 (코드 바꾸면 자동 재시작)
uv run pytest                             # 테스트
```

- http://127.0.0.1:8000/docs — API 테스트 화면 (Swagger). 오른쪽 위 **Authorize**에 `admin` / 비밀번호를 넣으면 등록·삭제도 시험해 볼 수 있습니다.
- http://127.0.0.1:8000/health — 상태 확인
- 로컬 DB 파일: `data/gnuvil.db`

## Docker로 실행

```bash
docker compose up -d --build   # 빌드 후 백그라운드 실행 (.env 를 읽음)
docker compose logs -f         # 로그 보기
docker compose down            # 중지 (데이터 볼륨은 유지)
```

⚠️ `docker compose down -v` 는 데이터 볼륨까지 **삭제**합니다.

## 웹 화면

| 주소 | 내용 | 관리자 |
|---|---|---|
| `/` | 검색 (입력하면 바로 결과가 바뀜, 더 보기) | |
| `/doc/{id}` | 문서 보기 | |
| `/admin/` | 문서 목록·삭제 | ✅ |
| `/admin/add` | 웹 주소 / 파일 / 직접 입력으로 등록 | ✅ |
| `/admin/collect` | 키워드 수집 → 후보 고르기 | ✅ |

- 관리 화면에 들어가면 브라우저 로그인 창이 뜹니다. 아이디 `admin`, 비밀번호는 `GNUVIL_ADMIN_PASSWORD`.
  (HTTP Basic 방식이라 "로그아웃" 버튼이 없습니다. 브라우저를 완전히 닫으면 로그아웃됩니다.)
- **공개 범위:** 직접 입력·업로드한 글과 위키백과 글은 누구나 전문을 볼 수 있습니다. 다른 사이트에서 가져온 글은 저작권 보호를 위해 공개 화면·API에서 앞부분 300자와 원문 링크만 보여 주고, 관리자에게만 전문을 보여 줍니다.
- **CSRF 방지:** 다른 사이트에서 보낸 쓰기 요청(POST·DELETE 등)은 비밀번호가 맞아도 거부합니다 (`Sec-Fetch-Site`/`Origin` 헤더 확인).

## API (현재)

| 메서드 | 경로 | 설명 | 관리자 |
|---|---|---|---|
| GET | `/health` | 상태 확인 | |
| POST | `/documents` | 문서 등록 `{title, content}` | ✅ |
| POST | `/documents/upload` | `.txt`/`.md` 파일 업로드 (1MB 이하, UTF-8 또는 CP949) | ✅ |
| POST | `/documents/from-url` | 웹 페이지 본문만 뽑아 등록 `{url, title?}` | ✅ |
| GET | `/documents?limit=20&offset=0` | 목록 (최신순) | |
| GET | `/documents/{id}` | 상세 | |
| DELETE | `/documents/{id}` | 삭제 | ✅ |
| GET | `/search?q=...&limit=10&offset=0` | 검색 (관련도순, 매칭 부분 `<mark>` 표시) | |
| POST | `/collect` | 키워드 수집 시작 `{keyword, max_results?}` → 바로 `running` 상태로 응답 | ✅ |
| GET | `/collect` | 최근 수집 작업 20개 | ✅ |
| GET | `/collect/{id}` | 진행 상태 + 후보(제목, 요약, URL) | ✅ |
| POST | `/collect/{id}/accept` | 고른 후보를 문서로 저장 `{candidate_ids: [...]}` | ✅ |

### 키워드 수집 사용법

1. `POST /collect` 에 `{"keyword": "양자컴퓨터"}` → 응답의 `id` 를 기억
2. `GET /collect/{id}` 를 `status` 가 `done` 이 될 때까지 몇 초 간격으로 다시 조회 (실패하면 `failed` + `error`)
3. 후보의 `summary` 를 보고 고른 `id` 들을 `POST /collect/{id}/accept` 에 `{"candidate_ids": [1, 3]}` 로 보냄 → 이때 고른 문서의 본문을 가져옵니다
4. 이제 그 문서들이 검색됩니다. 고르지 않은 후보는 검색에 나오지 않습니다.

- 출처는 지금은 한국어 위키백과만 지원합니다 (`GNUVIL_WIKIPEDIA_LANGUAGE` 로 언어 변경 가능, 예: `en`).
- 동음이의어 문서는 후보에서 빠집니다. 이미 저장된 페이지는 `saved_document_id` 로 표시되고 다시 저장되지 않습니다.
- 수집은 한 번에 하나씩만 돌아갑니다. 수집 중에 서버가 재시작되면 그 작업은 `failed` 로 표시됩니다.
- 요청 한도: 수집은 검색 요청 1번, 저장은 고른 문서마다 1번. `GNUVIL_CONTACT` 가 없으면 요청 사이에 6.5초씩 쉽니다(분당 10회 이하).
  그래도 한도에 걸리면(HTTP 429) 저장된 것은 그대로 두고, 나머지는 `rate_limited` 로 건너뛰며 몇 초 뒤에 다시 하라고 알려 줍니다.

### URL 등록 규칙

- `http`/`https`, 기본 포트(80/443)만 허용. 사설·내부망 주소(`localhost`, `192.168.x.x`, `169.254.x.x` 등)는 거부합니다 (SSRF 방지, 리다이렉트도 매번 검사).
- 사이트의 `robots.txt`를 따릅니다 (User-agent 이름: `gnuvil`).
- 페이지는 5MB, 10초 이내여야 하고 HTML/텍스트만 받습니다.
- 같은 URL은 한 번만 저장됩니다 (`#` 뒤 부분은 무시).
- JavaScript로 내용을 그리는 사이트는 본문이 비어 보여 등록되지 않을 수 있습니다 (예: velog).
- 네이버 블로그(`blog.naver.com`)는 자동으로 모바일 주소(`m.blog.naver.com`)로 읽습니다.
- 프로그램의 접속을 막는 사이트(예: 티스토리, HTTP 403)는 등록되지 않습니다. 브라우저인 척 우회하지 않습니다.

### 검색 규칙

- 띄어쓰기로 나눈 단어가 **모두** 들어간 문서를 찾습니다 (`검색 python` → 둘 다 있는 문서).
- 부분 문자열로 찾으므로 조사가 붙어 있어도 됩니다 (`검색엔진` → "검색엔진은").
- 영어는 대소문자를 구분하지 않습니다.
- 3글자 이상 단어는 색인으로 빠르게 찾고 관련도(BM25, 제목 가중치 5배) 순으로 정렬합니다. 2글자 이하 단어(`검색`, `AI`)는 색인을 쓸 수 없어 전체를 훑어 찾습니다.
- 외래어와 영어는 서로 연결되지 않습니다 (`파이썬`으로 `Python`을 찾지는 못함).
