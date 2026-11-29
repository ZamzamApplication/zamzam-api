FROM python:3.12-slim

WORKDIR /app

RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends gosu tzdata libfribidi0 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system zamzam \
    && useradd --system --gid zamzam --home-dir /app zamzam

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY alembic.ini ./
COPY migrations/ ./migrations/
COPY app/ ./app/
RUN python -c "import app.main"
COPY docker-entrypoint.sh /usr/local/bin/zamzam-entrypoint
RUN chmod 0755 /usr/local/bin/zamzam-entrypoint \
    && chown -R zamzam:zamzam /app

EXPOSE 8080

ENTRYPOINT ["zamzam-entrypoint"]
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8080"]
