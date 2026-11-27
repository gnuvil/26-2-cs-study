# gnuvil

저장한 문서만 검색하는 개인용 검색엔진 (FastAPI + SQLite + Docker).
계획과 진행 상황은 [docs/PLAN.md](docs/PLAN.md)를 보세요.

## 설정

```bash
cp .env.example .env   # 그다음 .env 안의 GNUVIL_ADMIN_PASSWORD 를 채우기
```

- 등록·삭제는 관리자만 가능합니다. 아이디는 `admin`, 비밀번호는 `GNUVIL_ADMIN_PASSWORD`.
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

## API (현재)

| 메서드 | 경로 | 설명 | 관리자 |
|---|---|---|---|
| GET | `/health` | 상태 확인 | |
| POST | `/documents` | 문서 등록 `{title, content}` | ✅ |
| GET | `/documents?limit=20&offset=0` | 목록 (최신순) | |
| GET | `/documents/{id}` | 상세 | |
| DELETE | `/documents/{id}` | 삭제 | ✅ |
| GET | `/search?q=...&limit=10&offset=0` | 검색 (관련도순, 매칭 부분 `<mark>` 표시) | |

### 검색 규칙

- 띄어쓰기로 나눈 단어가 **모두** 들어간 문서를 찾습니다 (`검색 python` → 둘 다 있는 문서).
- 부분 문자열로 찾으므로 조사가 붙어 있어도 됩니다 (`검색엔진` → "검색엔진은").
- 영어는 대소문자를 구분하지 않습니다.
- 3글자 이상 단어는 색인으로 빠르게 찾고 관련도(BM25, 제목 가중치 5배) 순으로 정렬합니다. 2글자 이하 단어(`검색`, `AI`)는 색인을 쓸 수 없어 전체를 훑어 찾습니다.
- 외래어와 영어는 서로 연결되지 않습니다 (`파이썬`으로 `Python`을 찾지는 못함).
