FROM python:3.11-slim

WORKDIR /app

# Update package lists and install system-level CA certificates
RUN apt-get update && \
    apt-get install -y --no-install-recommends ca-certificates && \
    rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py .
COPY app.py .
COPY start.py .
COPY price_history.json* last_sent.json* ./

ENV PYTHONUNBUFFERED=1

CMD ["python", "start.py"]