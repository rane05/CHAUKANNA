FROM python:3.12-slim
WORKDIR /app/backend
COPY backend/requirements.txt backend/requirements-cloud.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-cloud.txt
COPY backend/ .
COPY frontend/ ../frontend/
ENV PORT=8080 DB_PATH=/tmp/chaukanna.db STORAGE_BACKEND=sqlite
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT} --ws-ping-interval 20 --ws-ping-timeout 20 --timeout-graceful-shutdown 30"]
