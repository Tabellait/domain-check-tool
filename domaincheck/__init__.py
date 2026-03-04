import logging
import os
from datetime import datetime, timezone, timedelta
from flask import Flask, flash, jsonify, redirect, render_template, request, url_for

try:
    from zoneinfo import ZoneInfo
except Exception:
    ZoneInfo = None

try:
    from dotenv import load_dotenv
except ModuleNotFoundError:
    load_dotenv = None
from flask_login import LoginManager
from sqlalchemy import text
from werkzeug.security import generate_password_hash

from .db import db


def create_app() -> Flask:
    if load_dotenv is not None:
        load_dotenv()

    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir))
    app = Flask(
        __name__,
        instance_relative_config=True,
        template_folder=os.path.join(project_root, "templates"),
        static_folder=os.path.join(project_root, "static"),
        static_url_path="/static",
    )

    # ── Production / environment configuration ────────────────
    is_production = os.environ.get("FLASK_ENV", "production").lower() == "production"

    app.config.setdefault("ASSET_VERSION", int(datetime.utcnow().timestamp()))

    secret_key = os.environ.get("SECRET_KEY")
    if not secret_key and is_production:
        import secrets as _s
        secret_key = _s.token_hex(32)
        app.logger.warning("SECRET_KEY not set — generated a random one. Sessions will not persist across restarts.")
    app.config["SECRET_KEY"] = secret_key if secret_key else "dev-secret-key"
    app.config["MAX_CONTENT_LENGTH"] = 33 * 1024 * 1024  # 33 MB (VT limit is 32 MB)
    app.config.setdefault(
        "SQLALCHEMY_DATABASE_URI",
        os.environ.get(
            "DATABASE_URL",
            f"sqlite:///{os.path.join(app.instance_path, 'domaincheck.sqlite3')}",
        ),
    )
    app.config.setdefault("SQLALCHEMY_TRACK_MODIFICATIONS", False)

    # ── Secure session cookies ────────────────────────────────
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    if os.environ.get("SECURE_COOKIES", "").lower() in ("1", "true", "yes"):
        app.config["SESSION_COOKIE_SECURE"] = True
    app.config["REMEMBER_COOKIE_HTTPONLY"] = True
    app.config["REMEMBER_COOKIE_SAMESITE"] = "Lax"

    # ── Reverse proxy support (Nginx / Apache) ────────────────
    proxy_count = int(os.environ.get("PROXY_COUNT", "0") or "0")
    if proxy_count > 0:
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=proxy_count, x_proto=proxy_count, x_host=proxy_count, x_prefix=proxy_count)

    # ── Logging ───────────────────────────────────────────────
    log_level = os.environ.get("LOG_LEVEL", "INFO").upper()
    logging.basicConfig(level=getattr(logging, log_level, logging.INFO), format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    prague_tz = ZoneInfo("Europe/Prague") if ZoneInfo else None

    @app.template_filter("prague_dt")
    def prague_dt(value, fmt: str = "%Y-%m-%d %H:%M:%S"):
        if value is None:
            return "—"
        dt = None
        if isinstance(value, datetime):
            dt = value
        elif isinstance(value, str):
            try:
                dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except Exception:
                dt = None
        if dt is None:
            return str(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        if prague_tz:
            dt = dt.astimezone(prague_tz)
        return dt.strftime(fmt)

    # ── Security headers ────────────────────────────────────
    @app.after_request
    def set_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
        if os.environ.get("SECURE_COOKIES", "").lower() in ("1", "true", "yes"):
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response

    # ── Error handlers (prevent stack-trace leaks) ────────────
    @app.errorhandler(404)
    def not_found(e):
        if request.accept_mimetypes.accept_json and not request.accept_mimetypes.accept_html:
            return jsonify({"ok": False, "error": "Not found."}), 404
        return render_template("error.html", code=404, message="Page not found."), 404

    @app.errorhandler(403)
    def forbidden(e):
        if request.accept_mimetypes.accept_json and not request.accept_mimetypes.accept_html:
            return jsonify({"ok": False, "error": "Forbidden."}), 403
        return render_template("error.html", code=403, message="Access denied."), 403

    @app.errorhandler(429)
    def rate_limited(e):
        if request.accept_mimetypes.accept_json and not request.accept_mimetypes.accept_html:
            return jsonify({"ok": False, "error": "Too many requests. Please slow down."}), 429
        flash("Too many requests. Please wait a moment and try again.", "danger")
        return redirect(url_for("main.login"))

    @app.errorhandler(500)
    def server_error(e):
        app.logger.error("Internal server error: %s", e)
        if request.accept_mimetypes.accept_json and not request.accept_mimetypes.accept_html:
            return jsonify({"ok": False, "error": "Internal server error."}), 500
        return render_template("error.html", code=500, message="Something went wrong. Please try again later."), 500

    # ── Session lifetime ──────────────────────────────────────
    session_hours = int(os.environ.get("SESSION_LIFETIME_HOURS", "24") or "24")
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=session_hours)

    os.makedirs(app.instance_path, exist_ok=True)

    db.init_app(app)

    login_manager = LoginManager()
    login_manager.login_view = "main.login"
    login_manager.session_protection = "strong"
    login_manager.init_app(app)

    from .models import User

    @login_manager.user_loader
    def load_user(user_id: str):
        try:
            return User.query.get(int(user_id))
        except Exception:
            return None

    from .routes import bp as main_bp

    app.register_blueprint(main_bp)

    with app.app_context():
        from . import models  # noqa: F401
        from .models import AppSettings, CheckRun, SchedulerRun, User

        db.create_all()

        try:
            now = datetime.utcnow()

            stale_runs = (
                SchedulerRun.query.filter(
                    SchedulerRun.status == "running",
                    SchedulerRun.finished_at.is_(None),
                )
                .order_by(SchedulerRun.started_at.asc())
                .all()
            )
            for r in stale_runs:
                r.status = "error"
                r.error = r.error or "Run was interrupted (app restarted)."
                r.finished_at = now

            stale_checks = (
                CheckRun.query.filter(
                    CheckRun.status == "running",
                    CheckRun.finished_at.is_(None),
                )
                .order_by(CheckRun.started_at.asc())
                .all()
            )
            for cr in stale_checks:
                cr.status = "error"
                cr.error = cr.error or "Check was interrupted (app restarted)."
                cr.finished_at = now

            if stale_runs or stale_checks:
                db.session.commit()
        except Exception:
            try:
                db.session.rollback()
            except Exception:
                pass

        try:
            cols = db.session.execute(text("PRAGMA table_info(app_settings)")).fetchall()
            col_names = {row[1] for row in cols}
            if "slack_enabled" not in col_names:
                db.session.execute(
                    text("ALTER TABLE app_settings ADD COLUMN slack_enabled BOOLEAN NOT NULL DEFAULT 0")
                )
            if "slack_webhook_url" not in col_names:
                db.session.execute(text("ALTER TABLE app_settings ADD COLUMN slack_webhook_url VARCHAR(2000)"))
            db.session.commit()
        except Exception:
            db.session.rollback()

        try:
            cols = db.session.execute(text("PRAGMA table_info(check_run)")).fetchall()
            col_names = {row[1] for row in cols}
            if "scheduler_run_id" not in col_names:
                db.session.execute(text("ALTER TABLE check_run ADD COLUMN scheduler_run_id INTEGER"))
            db.session.commit()
        except Exception:
            db.session.rollback()

        try:
            cols = db.session.execute(text("PRAGMA table_info(scheduler_run)")).fetchall()
            col_names = {row[1] for row in cols}
            if "report_json" not in col_names:
                db.session.execute(text("ALTER TABLE scheduler_run ADD COLUMN report_json TEXT"))
            db.session.commit()
        except Exception:
            db.session.rollback()

        try:
            cols = db.session.execute(text("PRAGMA table_info(user)")).fetchall()
            col_names = {row[1] for row in cols}
            if "is_admin" not in col_names:
                db.session.execute(
                    text("ALTER TABLE user ADD COLUMN is_admin BOOLEAN NOT NULL DEFAULT 0")
                )
                db.session.commit()
        except Exception:
            db.session.rollback()

        try:
            cols = db.session.execute(text("PRAGMA table_info(domain)")).fetchall()
            col_names = {row[1] for row in cols}
            if "last_alert_hash" not in col_names:
                db.session.execute(text("ALTER TABLE domain ADD COLUMN last_alert_hash VARCHAR(64)"))
            if "last_alert_sent_at" not in col_names:
                db.session.execute(text("ALTER TABLE domain ADD COLUMN last_alert_sent_at DATETIME"))
            if "sort_order" not in col_names:
                db.session.execute(text("ALTER TABLE domain ADD COLUMN sort_order INTEGER NOT NULL DEFAULT 0"))
            db.session.commit()
        except Exception:
            db.session.rollback()

        try:
            cols = db.session.execute(text("PRAGMA table_info(user)")).fetchall()
            col_names = {row[1] for row in cols}
            if "totp_secret" not in col_names:
                db.session.execute(text("ALTER TABLE user ADD COLUMN totp_secret VARCHAR(64)"))
            if "totp_enforced" not in col_names:
                db.session.execute(text("ALTER TABLE user ADD COLUMN totp_enforced BOOLEAN NOT NULL DEFAULT 0"))
            db.session.commit()
        except Exception:
            db.session.rollback()

        if User.query.count() == 0:
            admin_username = (os.environ.get("ADMIN_USERNAME") or "").strip().lower()
            admin_password = os.environ.get("ADMIN_PASSWORD") or ""
            if admin_username and admin_password:
                user = User(
                    username=admin_username,
                    password_hash=generate_password_hash(admin_password),
                    is_admin=True,
                )
                db.session.add(user)
                db.session.commit()

        if AppSettings.query.count() == 0:
            db.session.add(AppSettings())
            db.session.commit()

        try:
            SchedulerRun.query.filter(
                SchedulerRun.status == "running",
                SchedulerRun.finished_at.is_(None),
            ).update(
                {
                    "status": "interrupted",
                    "finished_at": datetime.utcnow(),
                    "error": "Interrupted",
                },
                synchronize_session=False,
            )
            db.session.commit()
        except Exception:
            db.session.rollback()

        try:
            db.session.execute(
                text(
                    "DELETE FROM check_run WHERE finished_at IS NOT NULL AND id NOT IN (SELECT MAX(id) FROM check_run GROUP BY domain_id)"
                )
            )
            db.session.commit()
        except Exception:
            db.session.rollback()

    return app
