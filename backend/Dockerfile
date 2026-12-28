# syntax=docker/dockerfile:1
FROM python:3.13-slim AS build
COPY --from=astral/uv:0.9 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# EXTRAS=ml adds PyTorch and the embedding model used for semantic drift
ARG EXTRAS=""
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project \
      $(for e in $EXTRAS; do printf -- '--extra %s ' "$e"; done)

FROM python:3.13-slim
RUN useradd --uid 1000 --create-home app
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY . .
RUN mkdir -p /data /home/app/.cache/huggingface && chown -R app:app /data /home/app/.cache
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
