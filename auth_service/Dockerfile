FROM python:3.11-slim

WORKDIR /app

# Copy and install dependencies first (for better caching)
COPY auth_service/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir --trusted-host pypi.org --trusted-host files.pythonhosted.org -r requirements.txt

# Copy shared dependencies from root
COPY database.py /app/database.py

# Copy application code to preserve package structure
COPY auth_service /app/auth_service/

# Expose port
EXPOSE 8000

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD python -c "import httpx; httpx.get('http://localhost:8000/health', timeout=3.0)" || exit 1

# Run application
CMD ["python", "-m", "auth_service.app"]
