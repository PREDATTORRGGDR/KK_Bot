FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \n    MALLOC_ARENA_MAX=2

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY keykey ./keykey
RUN useradd --create-home --uid 1000 keykey \
    && mkdir -p /app/data /app/media /app/logs \
    && chown -R keykey:keykey /app
USER keykey

CMD ["python", "-m", "keykey.main"]
