FROM --platform=$BUILDPLATFORM golang:1.26-alpine AS motor
WORKDIR /src
COPY motor/go.mod motor/go.sum ./
RUN go mod download
COPY motor/*.go ./
ARG TARGETOS TARGETARCH
RUN CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -mod=readonly -trimpath -o /wyze-motor .

FROM python:3.13-slim

WORKDIR /app
COPY --from=motor /wyze-motor /app/
COPY server.py ui.py pan3.py ptz.py watchdog.py registry.py /app/

ENV PYTHONUNBUFFERED=1
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python3 -c "import os,urllib.request; p=int(os.getenv('DASHBOARD_PORT','8080')); p and urllib.request.urlopen(f'http://127.0.0.1:{p}/health',timeout=3)" || exit 1
CMD ["python3", "/app/server.py"]
