FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PORT=8000

RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr pandoc \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .
RUN useradd --create-home --uid 1000 app && chown -R app /app
USER app

EXPOSE 8000
CMD ["sh", "-c", "exec gunicorn app:app --workers 2 --timeout 300 --bind 0.0.0.0:${PORT}"]
