# Build stage: compile the Rust measurement kernel.
FROM rust:1.83-slim AS kernel
WORKDIR /build
COPY Cargo.toml Cargo.lock ./
COPY crates ./crates
RUN cargo build --release -p lenslab-kernel --bins

# Runtime stage: Python adapter + API with the compiled kernel on PATH.
FROM python:3.12-slim
ENV PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    LENSLAB_HOST=0.0.0.0 \
    LENSLAB_PORT=8000 \
    LENSLAB_DATA_DIR=/app/var
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 --shell /usr/sbin/nologin lenslab
WORKDIR /app
COPY pyproject.toml README.md ./
COPY lenslab_video ./lenslab_video
COPY lenslab_api ./lenslab_api
COPY lenslab_eval ./lenslab_eval
COPY lenslab_pipeline ./lenslab_pipeline
COPY lenslab_analysis ./lenslab_analysis
COPY lenslab_domains ./lenslab_domains
COPY docs ./docs
COPY examples ./examples
RUN pip install --no-cache-dir ".[api]" \
    && mkdir -p /app/var \
    && chown -R lenslab:lenslab /app
COPY --from=kernel /build/target/release/lenslab-kernel /usr/local/bin/lenslab-kernel
COPY --from=kernel /build/target/release/lenslab-validate /usr/local/bin/lenslab-validate
COPY --from=kernel /build/target/release/lenslab-inspect /usr/local/bin/lenslab-inspect
USER lenslab
EXPOSE 8000
# Persist uploads, job records, and pipeline artifacts at /app/var.
VOLUME ["/app/var"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/readyz', timeout=3)"
CMD ["lenslab-api"]
