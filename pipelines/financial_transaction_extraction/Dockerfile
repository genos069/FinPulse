FROM python:3.12-slim

# Tesseract is a system binary needed by pytesseract (OCR of scanned/photo statements).
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr libgl1 libglib2.0-0 \
 && rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY requirements-render.txt .
RUN pip install -r requirements-render.txt

COPY . .

# Render injects PORT (default 10000). Exactly ONE process: the job worker runs as a thread inside it.
EXPOSE 10000
CMD ["sh", "-c", "uvicorn app:app --host 0.0.0.0 --port ${PORT:-10000} --workers 1"]
