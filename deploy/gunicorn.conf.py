"""Production Gunicorn configuration for SignAssist Django REST backend."""

import multiprocessing
import os

bind = os.getenv("GUNICORN_BIND", "127.0.0.1:8000")
workers = int(os.getenv("GUNICORN_WORKERS", str(max(2, min(4, multiprocessing.cpu_count() + 1)))))
worker_class = "sync"
threads = int(os.getenv("GUNICORN_THREADS", "2"))
timeout = int(os.getenv("GUNICORN_TIMEOUT", "60"))
graceful_timeout = 30
keepalive = 5
max_requests = 1000
max_requests_jitter = 100

accesslog = "-"
errorlog = "-"
loglevel = os.getenv("GUNICORN_LOG_LEVEL", "info")
capture_output = True


def on_starting(server):
    """Temporary one-time migration hook for Render Free (runs once in master before workers fork)."""
    import subprocess
    import sys

    subprocess.run([sys.executable, "manage.py", "migrate", "accounts", "0003_user_username", "--noinput"], check=True)
    subprocess.run([sys.executable, "manage.py", "migrate", "sync", "0001_initial", "--noinput"], check=True)
    subprocess.run([sys.executable, "manage.py", "check"], check=True)
