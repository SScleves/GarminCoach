FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY bot/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt pytest
COPY bot/coach_bot ./coach_bot
COPY bot/tests ./tests
RUN useradd -u 1000 -m app
USER app
CMD ["python", "-m", "coach_bot.main"]
