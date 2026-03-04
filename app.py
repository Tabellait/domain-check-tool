import os

from domaincheck import create_app
from domaincheck.scheduler import start_scheduler

app = create_app()

if __name__ == "__main__":
    host = os.environ.get("HOST", "0.0.0.0")
    debug = True
    if (not debug) or os.environ.get("WERKZEUG_RUN_MAIN") == "true":
        start_scheduler(app)
    app.run(host=host, port=9444, debug=debug)
