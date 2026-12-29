FROM python:3.13-slim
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
