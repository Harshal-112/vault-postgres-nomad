
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN groupadd --system app && \
    useradd --system --gid app --create-home app

WORKDIR /app

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=app:app db_service.py .

RUN mkdir -p /app/secrets && \
    chown app:app /app/secrets && \
    chmod 0700 /app/secrets

USER app

CMD ["python", "-u", "db_service.py"]
