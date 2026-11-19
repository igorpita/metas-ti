FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements and install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY app.py glpi_service.py matriz_competencias_equipe_ti_oab_ba.csv ./
COPY templates/ templates/
COPY static/ static/

# Create database directory with proper permissions
RUN mkdir -p /app/data && chmod 777 /app/data

# Copy entrypoint script
COPY entrypoint.sh .
RUN chmod +x entrypoint.sh

# Expose port
EXPOSE 5000

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:5000/ || exit 1

# Run via entrypoint
ENTRYPOINT ["./entrypoint.sh"]
