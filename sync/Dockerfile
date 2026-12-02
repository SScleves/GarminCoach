FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY sync/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt pytest
COPY sync/garmin_sync ./garmin_sync
COPY sync/tests ./tests
COPY db ./db
RUN useradd -u 1000 -m app && mkdir -p /data && chown app /data
USER app
CMD ["python", "-m", "garmin_sync.main"]
