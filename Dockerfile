# Optional: run anywhere that supports Docker (Fly.io, Railway, Koyeb, a VPS...).
FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY static ./static
# Run as an unprivileged user, not root.
RUN useradd --create-home appuser && mkdir -p /srv/data && chown appuser /srv/data
USER appuser
ENV PORT=8000
EXPOSE 8000
# Keep ONE worker: live-quiz rooms live in memory. Set DATABASE_URL for ranked runs.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
