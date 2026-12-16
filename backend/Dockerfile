FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8000

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY schemas.py main.py evaluator.py ./
COPY agent/ ./agent/
COPY backend/ ./backend/
COPY tools/ ./tools/
COPY scripts/ ./scripts/

RUN chmod +x /app/backend/start.sh && \
    mkdir -p /app/dataset /app/traces /app/cache /app/uploads

EXPOSE 8000

CMD ["/app/backend/start.sh"]
