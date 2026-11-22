FROM python:3.13-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    avahi-daemon \
    libnss-mdns \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

ENV PORT=5000 \
    ADMIN_PORT=5001 \
    USE_MOCKS=true \
    MDNS_NAME=pulsebox \
    DATA_DIR=/app/data \
    IN_DOCKER=true \
    PYTHONUNBUFFERED=1

EXPOSE 5000 5001

CMD ["python", "app.py"]
