# syntax=docker/dockerfile:1
#
# Wyze Protect Bridge — SELF-CONTAINED image.
#
# Bundles everything into ONE container so no separate upstream container is
# required:
#   1. wyze-bridge Go streaming engine (pinned, AGPL-3.0) — Wyze API auth,
#      camera discovery, TUTK P2P + WebRTC/KVS stream orchestration, WebUI.
#   2. go2rtc v1.9.14 (MIT) — stream multiplexer: RTSP out, WebRTC out,
#      JPEG snapshots, native wyze:// producers.
#   3. gwell-proxy (same pinned source) — GW_GC1/GW_GC2 LAN sidecar.
#   4. onvif-bridge (this repo) — Python ONVIF/WS-Discovery/PTZ/dashboard
#      layer for UniFi Protect & Keystone.
#
# Engine pin is explicit and reviewed — see engine/UPSTREAM.md. Never float it.

ARG GO2RTC_VERSION=1.9.14
ARG ENGINE_REF=37c7a60e333d848867663087740415be71e736c0
ARG ENGINE_REPO=https://github.com/IDisposable/docker-wyze-bridge.git

# ── Stage 1: fetch go2rtc prebuilt binary + video-rtc.js ────────────────────
FROM alpine:3.21 AS go2rtc-fetch
ARG GO2RTC_VERSION
ARG TARGETARCH
RUN apk add --no-cache curl ca-certificates && \
    ARCH="${TARGETARCH}"; \
    if [ -z "$ARCH" ]; then \
      case "$(uname -m)" in \
        x86_64) ARCH=amd64 ;; aarch64) ARCH=arm64 ;; \
        armv7l|armv6l) ARCH=arm ;; *) ARCH="$(uname -m)" ;; \
      esac; \
    fi; \
    if [ "$ARCH" = "arm" ]; then ARCH="arm"; fi; \
    curl -fsSL \
      "https://github.com/AlexxIT/go2rtc/releases/download/v${GO2RTC_VERSION}/go2rtc_linux_${ARCH}" \
      -o /go2rtc && \
    chmod +x /go2rtc && \
    curl -fsSL \
      "https://github.com/AlexxIT/go2rtc/raw/v${GO2RTC_VERSION}/www/video-rtc.js" \
      -o /video-rtc.js

# ── Stage 2: build the pinned Go engine ─────────────────────────────────────
FROM golang:1.26.4-alpine AS engine-build
RUN apk add --no-cache git ca-certificates
ARG ENGINE_REPO
ARG ENGINE_REF
WORKDIR /src
RUN git clone "$ENGINE_REPO" . && git checkout "$ENGINE_REF"
COPY --from=go2rtc-fetch /video-rtc.js ./internal/webui/static/video-rtc.js
ARG ENGINE_VERSION=dev
RUN CGO_ENABLED=0 GOOS=linux \
    go build -ldflags="-s -w -X main.Version=${ENGINE_VERSION}" \
    -o /wyze-bridge ./cmd/wyze-bridge && \
    CGO_ENABLED=0 GOOS=linux \
    go build -ldflags="-s -w" \
    -o /gwell-proxy ./cmd/gwell-proxy

FROM --platform=$BUILDPLATFORM golang:1.26-alpine AS motor
WORKDIR /src
COPY onvif-bridge/motor/go.mod onvif-bridge/motor/go.sum ./
RUN go mod download
COPY onvif-bridge/motor/*.go ./
ARG TARGETOS TARGETARCH
RUN CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -mod=readonly -trimpath -o /wyze-motor .

# ── Stage 3: runtime ────────────────────────────────────────────────────────
FROM alpine:3.21

# ffmpeg: go2rtc JPEG snapshots (/api/frame.jpeg) + gwell-proxy RTSP push.
RUN apk add --no-cache ca-certificates tzdata ffmpeg python3 && \
    mkdir -p /config /media/snapshots /media/recordings /app

COPY --from=engine-build  /wyze-bridge  /usr/local/bin/wyze-bridge
COPY --from=engine-build  /gwell-proxy  /usr/local/bin/gwell-proxy
COPY --from=go2rtc-fetch  /go2rtc       /usr/local/bin/go2rtc
COPY --from=motor /wyze-motor /app/
COPY onvif-bridge/*.py /app/
ENV PTZ_PRESETS_JSON=/config/ptz-presets.json
COPY docker/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh /usr/local/bin/wyze-bridge /usr/local/bin/go2rtc

# Engine WebUI :5000 (configurable via BRIDGE_PORT), go2rtc API :1984,
# go2rtc RTSP :8555, ONVIF dashboard :8088, ONVIF per-cam :8001+.
EXPOSE 5000 1984 8555 8889 8088

VOLUME ["/config", "/media"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python3 -c "import os,urllib.request; p=int(os.getenv('DASHBOARD_PORT','8088')); urllib.request.urlopen(f'http://127.0.0.1:{p}/health',timeout=3)" || exit 1

ENV PYTHONUNBUFFERED=1 \
    STATE_DIR=/config \
    BRIDGE_PORT=5000 \
    DASHBOARD_PORT=8088 \
    RTSP_PORT=8555 \
    WYZE_BRIDGE_URL=http://127.0.0.1:5000 \
    GO2RTC_YAML=/config/go2rtc.yaml \
    STATE_JSON=/config/wyze-bridge.state.json \
    ONVIF_REGISTRY_FILE=/config/onvif-registry.json \
    TELEMETRY_ID_FILE=/config/.telemetry_id
# NOTE: do NOT set GO2RTC_URL here — the engine reads the same variable and
# would switch to "external go2rtc" mode instead of spawning its own.
# The Python layer's built-in default (http://127.0.0.1:1984) already points
# at the engine-spawned go2rtc.

ENTRYPOINT ["/entrypoint.sh"]