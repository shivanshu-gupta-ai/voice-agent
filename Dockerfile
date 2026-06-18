# SkyOwl Nova Sonic Voice — ECS Fargate (CloudFront + ALB + WSS)

FROM public.ecr.aws/docker/library/python:3.13-slim AS builder

WORKDIR /app
COPY pyproject.toml .
COPY app/ ./app/
RUN pip install --no-cache-dir .

FROM public.ecr.aws/docker/library/python:3.13-slim

RUN apt-get update && \
    apt-get install -y --no-install-recommends ca-certificates curl && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY --from=builder /usr/local/lib/python3.13/site-packages /usr/local/lib/python3.13/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin
COPY app/ ./app/
COPY pyproject.toml .

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=8080

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD curl -f "http://localhost:${PORT}/health" || exit 1

RUN groupadd -r appuser && useradd -r -g appuser -s /bin/false appuser
USER appuser

CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]