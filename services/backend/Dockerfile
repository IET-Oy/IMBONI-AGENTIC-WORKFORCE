FROM python:3.15-slim
# Reads scans and pictures. One pack for each language that companies can choose.
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
    tesseract-ocr-fin tesseract-ocr-swe tesseract-ocr-fra tesseract-ocr-deu tesseract-ocr-spa \
    tesseract-ocr-por tesseract-ocr-ita tesseract-ocr-nld tesseract-ocr-swa tesseract-ocr-ara \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir 'uv>=0.11,<0.12'
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY imboni ./imboni
RUN uv sync --frozen --no-dev --no-editable
RUN useradd --system app
USER app
ENV PATH=/app/.venv/bin:$PATH
CMD ["sh", "-c", "exec uvicorn --factory imboni.main:create_app --host 0.0.0.0 --port ${PORT:-8000}"]
