ARG V2_BASE=scratch
FROM --platform=$BUILDPLATFORM golang:1.26-alpine AS motor
WORKDIR /src
COPY motor/go.mod motor/go.sum ./
RUN go mod download
COPY motor/*.go ./
ARG TARGETOS TARGETARCH
RUN CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -mod=readonly -trimpath -o /wyze-motor .

# Explicit target only. Inherit the installed engine, entrypoint and health check.
FROM ${V2_BASE} AS selfcontained
RUN test -x /entrypoint.sh && test -x /usr/local/bin/wyze-bridge && test -x /usr/local/bin/go2rtc
COPY --from=motor /wyze-motor /app/
COPY server.py ui.py pan3.py ptz.py watchdog.py registry.py events.py wake.py /app/
ENV PTZ_PRESETS_JSON=/config/ptz-presets.json

FROM python:3.13-slim

WORKDIR /app
COPY --from=motor /wyze-motor /app/
COPY server.py ui.py pan3.py ptz.py watchdog.py registry.py events.py wake.py /app/

ENV PYTHONUNBUFFERED=1
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python3 -c "import os,urllib.request; p=int(os.getenv('DASHBOARD_PORT','8080')); p and urllib.request.urlopen(f'http://127.0.0.1:{p}/health',timeout=3)" || exit 1
CMD ["python3", "/app/server.py"]
