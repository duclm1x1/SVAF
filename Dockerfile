FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SVAF_OUTPUT_DIR=/data \
    SVAF_MCP_TRANSPORT=http \
    SVAF_MCP_HOST=0.0.0.0 \
    SVAF_MCP_PORT=8090

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md ./
COPY python ./python

RUN pip install --no-cache-dir ".[mcp]"

RUN mkdir -p /data
VOLUME ["/data"]
EXPOSE 8090

ENTRYPOINT ["svaf-mcp", "--http"]
