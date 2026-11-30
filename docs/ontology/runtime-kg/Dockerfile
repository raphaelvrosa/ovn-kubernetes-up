FROM python:3.11-slim

LABEL maintainer="OVN-Kubernetes Team"
LABEL description="OVN-Kubernetes Runtime Knowledge Graph Validation Runner"
LABEL version="1.0.0"

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements files
COPY infra/requirements-phase2.txt /app/requirements.txt

# Install Python dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY queries/ /app/queries/
COPY loader/ /app/loader/
COPY extractors/ /app/extractors/

# Copy validation runner and alertmanager client
COPY deployment/validation_entrypoint.py /app/validation_entrypoint.py
COPY deployment/alertmanager_client.py /app/alertmanager_client.py

# Create non-root user
RUN useradd -m -u 1000 validator && \
    chown -R validator:validator /app

USER validator

# Set environment defaults
ENV NEO4J_URL="bolt://neo4j:7687" \
    NEO4J_USER="neo4j" \
    CONFIG_FILE="/etc/validation/validation-config.json" \
    CLUSTER_NAME="unknown" \
    PYTHONUNBUFFERED=1

# Entrypoint
ENTRYPOINT ["python3", "/app/validation_entrypoint.py"]
CMD ["--help"]
