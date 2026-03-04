"""Gunicorn configuration for production deployment."""
import os
import multiprocessing

# Bind
bind = "{}:{}".format(
    os.environ.get("BIND_HOST", "0.0.0.0"),
    os.environ.get("BIND_PORT", "9444"),
)

# Workers — default to (2 × CPU) + 1, capped for SQLite safety
_default_workers = min((2 * multiprocessing.cpu_count()) + 1, 4)
workers = int(os.environ.get("GUNICORN_WORKERS", str(_default_workers)))

# Use gthread worker class so the background scheduler thread works
worker_class = "gthread"
threads = 2

# Timeouts
timeout = 120
graceful_timeout = 30
keepalive = 5

# Preload app so the scheduler starts once, not per-worker
preload_app = True

# Logging
accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("LOG_LEVEL", "info").lower()

# Security
limit_request_line = 8190
limit_request_fields = 100
limit_request_field_size = 8190

# Process naming
proc_name = "it-tools"
