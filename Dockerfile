# Read-only results dashboard for Google Cloud Run (see docs/DEPLOY.md).
# Build: docker build -t cr-agent-dashboard .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CR_DASHBOARD_READONLY=1

WORKDIR /app
COPY requirements-dashboard.txt .
RUN pip install --no-cache-dir -r requirements-dashboard.txt \
    && useradd --create-home --uid 10001 app

COPY --chown=app:app dashboard/ dashboard/
COPY --chown=app:app config/cards.json config/cards.json
COPY --chown=app:app runs/ runs/
COPY --chown=app:app .streamlit/ .streamlit/

USER app
EXPOSE 8080
# Cloud Run supplies $PORT; listen on all interfaces inside the container (the local config binds 127.0.0.1).
CMD ["sh", "-c", "exec streamlit run dashboard/app.py --server.address=0.0.0.0 --server.port=${PORT:-8080} --server.headless=true"]