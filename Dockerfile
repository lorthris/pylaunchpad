# Multi-stage production Dockerfile for PyLaunchpad

# Stage 1: Build dependencies
FROM python:3.15-slim AS builder

WORKDIR /build

RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml .
RUN pip install --no-cache-dir --user .

# Stage 2: Final minimal runtime image
FROM python:3.15-slim

WORKDIR /app

# Create non-root user
# Without --home a system user gets /nonexistent, and Python never finds the copied packages.
RUN addgroup --system --gid 1001 appgroup && \
    adduser --system --uid 1001 --gid 1001 --home /home/appuser appuser

# Copy installed Python packages from builder
COPY --from=builder /root/.local /home/appuser/.local
ENV PATH=/home/appuser/.local/bin:$PATH
ENV ENVIRONMENT=production
# The builder installs the package without its code, so the pylaunchpad command needs this path.
ENV PYTHONPATH=/app

# Copy application code
COPY pylaunchpad /app/pylaunchpad
COPY pyproject.toml /app/

# Set file permissions
RUN mkdir -p /app/data && chown -R appuser:appgroup /app
USER appuser

EXPOSE 8000

# Health check
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/v1/health')" || exit 1

CMD ["uvicorn", "pylaunchpad.app:app", "--host", "0.0.0.0", "--port", "8000"]
