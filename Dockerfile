FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --extra ui --no-install-project

COPY . .
RUN uv sync --frozen --no-dev --extra ui

ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8501
# Mount your own data with: -v $PWD/profile.yaml:/app/profile.yaml -v $PWD/resumes:/app/resumes
CMD ["streamlit", "run", "app/streamlit_app.py", "--server.address=0.0.0.0", "--server.port=8501"]
