# Build stage: compile the Rust measurement kernel.
FROM rust:1.83-slim AS kernel
WORKDIR /build
COPY Cargo.toml Cargo.lock ./
COPY crates ./crates
RUN cargo build --release -p lenslab-kernel --bins

# Runtime stage: Python adapter + API with the compiled kernel on PATH.
FROM python:3.12-slim
ENV PIP_NO_CACHE_DIR=1 PYTHONDONTWRITEBYTECODE=1 LENSLAB_HOST=0.0.0.0 LENSLAB_PORT=8000
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml README.md ./
COPY lenslab_video ./lenslab_video
COPY lenslab_api ./lenslab_api
COPY lenslab_eval ./lenslab_eval
COPY lenslab_pipeline ./lenslab_pipeline
COPY docs ./docs
COPY examples ./examples
RUN pip install --no-cache-dir ".[api]"
COPY --from=kernel /build/target/release/lenslab-kernel /usr/local/bin/lenslab-kernel
COPY --from=kernel /build/target/release/lenslab-validate /usr/local/bin/lenslab-validate
COPY --from=kernel /build/target/release/lenslab-inspect /usr/local/bin/lenslab-inspect
EXPOSE 8000
# LENSLAB_DATA_DIR should be mounted to persist uploads and job records.
VOLUME ["/app/var"]
CMD ["lenslab-api"]
