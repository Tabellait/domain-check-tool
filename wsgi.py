"""Production WSGI entry point for Gunicorn."""
import os
from domaincheck import create_app
from domaincheck.scheduler import start_scheduler

app = create_app()

# Start the background scheduler when Gunicorn loads the app
start_scheduler(app)
