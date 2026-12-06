# arm64 Debian trixie (glibc 2.41, as BananaOS 0.5.x) for the companions and panel-lease, plus the DejaVu font.
FROM --platform=linux/arm64 debian:trixie
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential make pkg-config libsdl2-dev libsdl2-ttf-dev libdrm-dev fonts-dejavu-core ca-certificates \
    && rm -rf /var/lib/apt/lists/*
