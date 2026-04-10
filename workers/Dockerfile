FROM python:3.11-slim

WORKDIR /app

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir --trusted-host pypi.org --trusted-host files.pythonhosted.org -r requirements.txt

# Copy worker code
COPY *.py ./

# Health check (ping Kafka)
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD python -c "import socket; socket.create_connection(('${KAFKA_BROKERS}'.split(':')[0], int('${KAFKA_BROKERS}'.split(':')[1])), timeout=5)" || exit 1

# Default command (override in docker-compose)
CMD ["python", "-u", "kafka_postgres_worker.py"]
