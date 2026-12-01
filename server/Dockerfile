FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml ./
COPY reviewbot ./reviewbot
RUN pip install --no-cache-dir . \
    && groupadd --gid 10001 reviewbot \
    && useradd --uid 10001 --gid 10001 --create-home reviewbot \
    && mkdir -p /data && chown reviewbot /data

USER reviewbot
ENV REVIEWBOT_DB=/data/reviews.db
EXPOSE 8000

# A API é o padrão; o coletor usa a mesma imagem com outro comando (ver deploy/docker-compose.yml).
CMD ["uvicorn", "--factory", "reviewbot.api:app_factory", "--host", "0.0.0.0", "--port", "8000"]
