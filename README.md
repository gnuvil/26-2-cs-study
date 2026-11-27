# gnuvil

저장한 문서만 검색하는 개인용 검색엔진 (FastAPI + SQLite + Docker).
계획과 진행 상황은 [docs/PLAN.md](docs/PLAN.md)를 보세요.

## 로컬 개발

```bash
uv sync                                   # 의존성 설치 (.venv 생성)
uv run fastapi dev src/lym_gnuvil/main.py # 개발 서버 (코드 바꾸면 자동 재시작)
uv run pytest                             # 테스트
```

- http://127.0.0.1:8000/docs — API 테스트 화면 (Swagger)
- http://127.0.0.1:8000/health — 상태 확인

## Docker로 실행

```bash
docker compose up -d --build   # 빌드 후 백그라운드 실행
docker compose logs -f         # 로그 보기
docker compose down            # 중지 (데이터 볼륨은 유지)
```
