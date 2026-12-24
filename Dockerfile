# Shared image for the HIRO API and worker (same code, different entrypoints).
FROM python:3.12-slim

WORKDIR /app

# System deps kept minimal. (psycopg[binary] ships its own libpq.)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src ./src
COPY migrations ./migrations
COPY alembic.ini .

# Default: run the API. The worker service overrides this with `python -m src.worker`.
EXPOSE 8000
CMD ["uvicorn", "src.api:app", "--host", "0.0.0.0", "--port", "8000"]
