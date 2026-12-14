FROM python:3.15-slim

WORKDIR /app
COPY server.py ui.py ptz.py watchdog.py registry.py events.py wake.py /app/

ENV PYTHONUNBUFFERED=1
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python3 -c "import os,urllib.request; p=int(os.getenv('DASHBOARD_PORT','8080')); p and urllib.request.urlopen(f'http://127.0.0.1:{p}/health',timeout=3)" || exit 1
CMD ["python3", "/app/server.py"]
