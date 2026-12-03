FROM rust:1.91-bookworm AS build
RUN apt-get update && apt-get install -y --no-install-recommends cmake clang && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY Cargo.toml Cargo.lock ./
COPY src ./src
RUN cargo build --release

FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg ca-certificates && rm -rf /var/lib/apt/lists/*
COPY --from=build /src/target/release/cracker-audio /usr/local/bin/cracker-audio
ENV BIND=0.0.0.0:8090 STORAGE_DIR=/data WHISPER_MODEL=/models/ggml-small.bin
EXPOSE 8090
CMD ["cracker-audio"]
