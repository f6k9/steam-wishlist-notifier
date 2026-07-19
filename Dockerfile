FROM python:3.11-slim

WORKDIR /app

# Update package lists and install system-level CA certificates
RUN apt-get update && \
    apt-get install -y --no-install-recommends ca-certificates && \
    rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY start.py ./
COPY apps/ ./apps/
COPY services/ ./services/

# Copy last_sent.json only (price_history, wishlist cache, chat history now live in SQLite)
COPY last_sent.json* ./

# Create log directory so the rotating file handler can write immediately
RUN mkdir -p /app/logs

ENV PYTHONUNBUFFERED=1

CMD ["python", "start.py"]