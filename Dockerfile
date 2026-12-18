# Сборка: docker build -t infobot .   Запуск: один контейнер (бот + Postgres внутри).
# Этап 1 — UI
FROM node:20-alpine AS site
WORKDIR /site
COPY new-site/package*.json ./
RUN npm ci
COPY new-site/ ./
RUN npm run build

# Этап 2 — Python + встроенный PostgreSQL (хостинги с одним контейнером)
FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

# Сервер Postgres + клиент (pg_dump/pg_restore для бэкапов на MIGRATEBASE_URL)
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        postgresql \
        postgresql-contrib \
        postgresql-client \
        ca-certificates \
        gosu \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
COPY --from=site /site/dist ./new-site/dist
# Корень Минцифры в системное хранилище. httpx всё равно берёт свой контекст в max_api.py.
RUN cp certs/russian_trusted_root_ca.pem /usr/local/share/ca-certificates/russian_trusted_root_ca.crt \
    && update-ca-certificates
RUN chmod +x scripts/docker-entrypoint.sh scripts/ensure_postgres.sh \
    && mkdir -p /app/data /var/run/postgresql \
    && chown -R postgres:postgres /var/run/postgresql

# По умолчанию Postgres внутри этого же контейнера (не нужен второй сервис db).
# Пишем в /app/data — на bot-host это та же папка, что в файловом менеджере.
# НЕ объявляем VOLUME /app/data: иначе Docker уводит запись в анонимный том,
# и в ФМ «/app/data» пусто, хотя бот видит студентов.
ENV IN_DOCKER=1 \
    EMBEDDED_POSTGRES=1 \
    DATA_DIR=/app/data \
    PGDATA=/app/data/pg

EXPOSE 8000
ENTRYPOINT ["bash", "scripts/docker-entrypoint.sh"]
