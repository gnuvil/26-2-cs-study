FROM python:3.14-slim

# uv binary, pinned to the same version used locally
COPY --from=ghcr.io/astral-sh/uv:0.12.10 /uv /bin/uv

WORKDIR /code

# UV_COMPILE_BYTECODE: precompile .pyc for faster startup
# UV_LINK_MODE=copy:   avoid hardlink warnings inside the image
# UV_NO_DEV:           skip dev-only packages such as pytest
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_DEV=1 \
    PATH="/code/.venv/bin:$PATH"

# 1) Install third-party dependencies only. This layer is cached and
#    rebuilt only when pyproject.toml or uv.lock change.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-install-project

# 2) Copy our code and install the project package itself.
COPY README.md ./
COPY src ./src
RUN uv sync --locked

# Run as an unprivileged user. /code/data is where the SQLite file will
# live; it is owned by this user so a named volume mounted there is writable.
RUN useradd --create-home --uid 1000 app \
    && mkdir -p /code/data \
    && chown app:app /code/data
USER app

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"

CMD ["uvicorn", "lym_gnuvil.main:app", "--host", "0.0.0.0", "--port", "8000"]
