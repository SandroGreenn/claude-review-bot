FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml ./
COPY reviewhub ./reviewhub
RUN pip install --no-cache-dir . \
    && groupadd --gid 10001 reviewhub \
    && useradd --uid 10001 --gid 10001 --create-home reviewhub \
    && mkdir -p /data /context && chown reviewhub:reviewhub /data /context
COPY web ./web

USER reviewhub
ENV REVIEWHUB_DB=/data/reviews.db \
    REVIEWHUB_WEB_DIR=/app/web \
    CONTEXT_DIR=/context/review-context
EXPOSE 8000

# API + painel. O coletor usa a mesma imagem: python -m reviewhub.collector --loop 3600
CMD ["uvicorn", "--factory", "reviewhub.api:app_factory", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
