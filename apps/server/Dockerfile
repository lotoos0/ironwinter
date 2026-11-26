FROM python:3.12-slim AS runtime
WORKDIR /srv
RUN pip install --no-cache-dir uv==0.6.17
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY app app
COPY migrations migrations
COPY alembic.ini .
RUN useradd --uid 10001 --create-home ironwinter
USER 10001
CMD [".venv/bin/uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers"]

FROM runtime AS verification
USER root
RUN uv sync --frozen
COPY tests tests
RUN chown -R 10001:10001 /srv
USER 10001
CMD [".venv/bin/pytest", "-q"]
