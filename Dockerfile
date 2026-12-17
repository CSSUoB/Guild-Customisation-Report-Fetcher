FROM python:3.15-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.15 /uv /uvx /bin/

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0

RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-install-project --no-dev

COPY css-reports/ /app/

ENV PATH="/app/.venv/bin:$PATH"

CMD ["python3", "app.py"]
