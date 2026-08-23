FROM python:3.12-slim

WORKDIR /app

# No uv.lock yet, so install straight from pyproject.toml.
# Once uv.lock exists, switch to: RUN pip install uv && uv sync --frozen --no-dev
COPY . .
RUN pip install --no-cache-dir .

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
