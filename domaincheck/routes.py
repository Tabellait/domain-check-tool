from __future__ import annotations

import json
import os
import csv
import io
import time
import socket
import subprocess
import hashlib
import secrets
import smtplib
import string
import re as _re
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
from types import SimpleNamespace

from sqlalchemy import or_
from sqlalchemy import func
from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, send_from_directory, session, url_for
from flask import Response
from flask_login import current_user, login_required, login_user, logout_user

try:
    import pyotp
except ImportError:
    pyotp = None
from werkzeug.security import check_password_hash, generate_password_hash

from .checks import dumps_result, run_domain_checks
from .db import db
from .forms import (
    AddDomainForm,
    AdminActionForm,
    AdminCreateUserForm,
    AdminSettingsForm,
    ImportDomainsForm,
    LoginForm,
    ManualCheckForm,
    ScheduleForm,
)
from .models import ApiKey, AppSettings, CheckRun, Domain, DomainTag, HealthAlert, PasswordHistory, QuickCheck, SchedulerRun, User, UserFavorite, domain_tags
from .scheduler import trigger_manual_cycle, trigger_ui_cycle
from .utils import is_valid_domain, normalize_domain

try:
    import dns.resolver  # type: ignore
except ModuleNotFoundError:
    dns = None

bp = Blueprint("main", __name__)


def _safe_next_url(raw: str | None) -> str | None:
    if not raw:
        return None
    v = str(raw).strip()
    if not v:
        return None
    if not v.startswith("/"):
        return None
    if v.startswith("//"):
        return None
    return v


@bp.get("/assets/numeto_icon.jpg")
def numeto_icon():
    icons_dir = os.path.join(current_app.template_folder or "", "icons")
    return send_from_directory(icons_dir, "numeto_icon.jpg")


def _purge_old_runs(domain_id: int, keep_run_id: int) -> None:
    try:
        CheckRun.query.filter(
            CheckRun.domain_id == domain_id,
            CheckRun.id != keep_run_id,
            CheckRun.finished_at.isnot(None),
        ).delete(synchronize_session=False)
        db.session.commit()
    except Exception:
        try:
            db.session.rollback()
        except Exception:
            pass


def _parse_result_json(result_json: str | None) -> dict | None:
    if not result_json:
        return None
    try:
        return json.loads(result_json)
    except Exception:
        return None


def _checklist_from_result(parsed: dict | None) -> list[dict]:
    summary = (parsed or {}).get("summary") or {}

    def ok_item(key: str, label: str):
        v = summary.get(key)
        if v is True:
            return {"label": label, "status": "ok"}
        if v is False:
            return {"label": label, "status": "bad"}
        return {"label": label, "status": "unknown"}

    def clean_item(key: str, label: str):
        v = summary.get(key)
        if v is True:
            return {"label": label, "status": "bad"}
        if v is False:
            return {"label": label, "status": "ok"}
        return {"label": label, "status": "unknown"}

    def tls_item(label: str = "TLS certificate"):
        supported = summary.get("tls_supported")
        ok = summary.get("tls_ok")
        verify_ok = summary.get("tls_verify_ok")
        days = summary.get("tls_days_remaining")

        if supported is False or supported is None:
            return {"label": label, "status": "unknown"}
        if verify_ok is False:
            return {"label": label, "status": "bad"}
        if ok is False:
            return {"label": label, "status": "bad"}
        if isinstance(days, int) and days <= 30:
            return {"label": label, "status": "warn"}
        return {"label": label, "status": "ok"}

    def spf_strength_item(label: str = "SPF policy"):
        v = summary.get("spf_all")
        if v == "hardfail":
            return {"label": label, "status": "ok"}
        if v == "softfail":
            return {"label": label, "status": "warn"}
        if v in ("neutral", "all"):
            return {"label": label, "status": "warn"}
        if v == "allowall":
            return {"label": label, "status": "bad"}
        return {"label": label, "status": "unknown"}

    def dmarc_strength_item(label: str = "DMARC policy"):
        pol = (summary.get("dmarc_policy") or "").lower()
        pct = summary.get("dmarc_pct")
        if not pol:
            return {"label": label, "status": "unknown"}
        if pol in ("reject", "quarantine"):
            if isinstance(pct, int) and pct < 100:
                return {"label": label, "status": "warn"}
            return {"label": label, "status": "ok"}
        if pol == "none":
            return {"label": label, "status": "warn"}
        return {"label": label, "status": "unknown"}

    def dmarc_present_item(label: str = "DMARC"):
        v = summary.get("has_dmarc")
        if v is True:
            return {"label": label, "status": "ok"}
        if v is False:
            return {"label": label, "status": "warn"}
        return {"label": label, "status": "unknown"}

    checks: list[dict] = []
    checks.append(ok_item("has_a_or_aaaa", "A/AAAA records"))
    checks.append(ok_item("has_mx", "MX records"))
    checks.append(ok_item("has_spf", "SPF"))
    if summary.get("has_spf") is True:
        checks.append(spf_strength_item("SPF strength"))
    checks.append(dmarc_present_item("DMARC"))
    if summary.get("has_dmarc") is True:
        checks.append(dmarc_strength_item("DMARC enforcement"))
    checks.append(tls_item("TLS"))

    if summary.get("domain_listed") is True:
        checks.append(clean_item("domain_listed", "Domain reputation"))
    if summary.get("a_or_aaaa_listed") is True:
        checks.append(clean_item("a_or_aaaa_listed", "A/AAAA DNSBL"))
    if summary.get("mx_listed") is True:
        checks.append(clean_item("mx_listed", "MX DNSBL"))

    return checks


def _report_rows_from_runlog(runlog: SchedulerRun) -> list[dict]:
    if not runlog.report_json:
        return []

    try:
        parsed = json.loads(runlog.report_json)
        rows = parsed.get("rows") or []
        if isinstance(rows, list):
            return rows
    except Exception:
        return []
    return []


def _active_scheduler_run() -> SchedulerRun | None:
    runlog = (
        SchedulerRun.query.filter(SchedulerRun.status == "running")
        .order_by(SchedulerRun.started_at.desc())
        .first()
    )
    if not runlog:
        return None

    now = datetime.utcnow()
    total = int(runlog.domains_total or 0)
    done = int((runlog.domains_ok or 0) + (runlog.domains_error or 0))

    try:
        check_total = int(
            db.session.query(func.count(CheckRun.id))
            .filter(CheckRun.scheduler_run_id == runlog.id)
            .scalar()
            or 0
        )
        check_finished = int(
            db.session.query(func.count(CheckRun.id))
            .filter(CheckRun.scheduler_run_id == runlog.id, CheckRun.finished_at.isnot(None))
            .scalar()
            or 0
        )
        check_running = max(check_total - check_finished, 0)
    except Exception:
        check_total = 0
        check_finished = 0
        check_running = 0

    effective_total = total or check_total
    effective_done = max(done, check_finished)

    # If the app crashed or restarted, we can end up with a SchedulerRun stuck
    # in "running" with no CheckRun rows ever created. Treat that as stale
    # quickly so the UI doesn't look like checks are continuously running.
    if check_total == 0 and (now - runlog.started_at) > timedelta(minutes=2):
        try:
            runlog.status = "error"
            runlog.error = "Run appears to have stopped unexpectedly."
            runlog.finished_at = now
            db.session.commit()
        except Exception:
            try:
                db.session.rollback()
            except Exception:
                pass
        return None

    if effective_total > 0 and effective_done >= effective_total:
        try:
            runlog.status = "ok"
            runlog.finished_at = now
            if not runlog.domains_total:
                runlog.domains_total = effective_total
            if not (runlog.domains_ok or runlog.domains_error):
                runlog.domains_ok = max(effective_done - int(runlog.domains_error or 0), 0)
            db.session.commit()
        except Exception:
            try:
                db.session.rollback()
            except Exception:
                pass
        return None

    try:
        last_finished = (
            db.session.query(func.max(CheckRun.finished_at))
            .filter(CheckRun.scheduler_run_id == runlog.id)
            .scalar()
        )
    except Exception:
        last_finished = None

    last_activity = last_finished or runlog.started_at
    stale_after = timedelta(minutes=5)
    if last_activity and (now - last_activity) > stale_after and (
        effective_total == 0 or effective_done < effective_total or check_running > 0
    ):
        try:
            runlog.status = "error"
            runlog.error = "Run appears to have stopped unexpectedly."
            runlog.finished_at = now
            db.session.commit()
        except Exception:
            try:
                db.session.rollback()
            except Exception:
                pass
        return None

    if total == 0 and check_total > 0:
        try:
            runlog.domains_total = check_total
            db.session.commit()
        except Exception:
            try:
                db.session.rollback()
            except Exception:
                pass

    return runlog


@bp.get("/admin/schedule/runs/<int:run_id>")
@login_required
def admin_schedule_run_detail(run_id: int):
    _require_admin()
    runlog = SchedulerRun.query.get_or_404(run_id)
    rows = _report_rows_from_runlog(runlog)

    flt = (request.args.get("filter") or "").strip().lower()
    if flt == "ok":
        rows = [r for r in rows if (r.get("status") == "ok")]
    elif flt == "error":
        rows = [r for r in rows if (r.get("status") != "ok")]

    sort = (request.args.get("sort") or "").strip().lower()
    if sort == "status":
        rows = sorted(rows, key=lambda r: (str(r.get("status") or ""), str(r.get("domain") or "")))
    elif sort == "domain":
        rows = sorted(rows, key=lambda r: str(r.get("domain") or ""))
    elif sort == "health":
        rows = sorted(rows, key=lambda r: (str(r.get("health") or ""), str(r.get("domain") or "")))

    return render_template(
        "admin_schedule_run.html",
        runlog=runlog,
        rows=rows,
        sort=sort,
        flt=flt,
    )


@bp.get("/admin/schedule/runs/<int:run_id>.csv")
@login_required
def admin_schedule_run_csv(run_id: int):
    _require_admin()
    runlog = SchedulerRun.query.get_or_404(run_id)
    rows = _report_rows_from_runlog(runlog)

    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(
        [
            "domain",
            "status",
            "health",
            "has_mx",
            "has_spf",
            "spf_all",
            "has_dmarc",
            "dmarc_policy",
            "a_or_aaaa_listed",
            "mx_listed",
            "domain_listed",
            "tls_supported",
            "tls_ok",
            "tls_days_remaining",
            "error",
        ]
    )
    for r in rows:
        s = r.get("summary") or {}
        w.writerow(
            [
                r.get("domain") or "",
                r.get("status") or "",
                r.get("health") or "",
                s.get("has_mx"),
                s.get("has_spf"),
                s.get("spf_all"),
                s.get("has_dmarc"),
                s.get("dmarc_policy"),
                s.get("a_or_aaaa_listed"),
                s.get("mx_listed"),
                s.get("domain_listed"),
                s.get("tls_supported"),
                s.get("tls_ok"),
                s.get("tls_days_remaining"),
                r.get("error") or "",
            ]
        )

    filename = f"scheduler_run_{runlog.id}.csv"
    return Response(
        out.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@bp.get("/runs/bulk/<int:run_id>")
@login_required
def bulk_run_detail(run_id: int):
    runlog = SchedulerRun.query.get_or_404(run_id)
    rows = _report_rows_from_runlog(runlog)

    q = (request.args.get("q") or "").strip()
    if q:
        ql = q.lower()
        rows = [r for r in rows if (ql in (str(r.get("domain") or "").lower()))]

    flt = (request.args.get("filter") or "").strip().lower()
    if flt == "ok":
        rows = [r for r in rows if (r.get("status") == "ok")]
    elif flt == "error":
        rows = [r for r in rows if (r.get("status") != "ok")]

    sort = (request.args.get("sort") or "").strip().lower()
    if sort == "status":
        rows = sorted(rows, key=lambda r: (str(r.get("status") or ""), str(r.get("domain") or "")))
    elif sort == "domain":
        rows = sorted(rows, key=lambda r: str(r.get("domain") or ""))
    elif sort == "health":
        rows = sorted(rows, key=lambda r: (str(r.get("health") or ""), str(r.get("domain") or "")))

    return render_template(
        "bulk_run_detail.html",
        runlog=runlog,
        rows=rows,
        sort=sort,
        flt=flt,
        q=q,
    )


@bp.get("/runs/bulk/<int:run_id>.csv")
@login_required
def bulk_run_csv(run_id: int):
    runlog = SchedulerRun.query.get_or_404(run_id)
    rows = _report_rows_from_runlog(runlog)

    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(
        [
            "domain",
            "status",
            "health",
            "has_mx",
            "has_spf",
            "spf_all",
            "has_dmarc",
            "dmarc_policy",
            "a_or_aaaa_listed",
            "mx_listed",
            "domain_listed",
            "tls_supported",
            "tls_ok",
            "tls_days_remaining",
            "error",
        ]
    )
    for r in rows:
        s = r.get("summary") or {}
        w.writerow(
            [
                r.get("domain") or "",
                r.get("status") or "",
                r.get("health") or "",
                s.get("has_mx"),
                s.get("has_spf"),
                s.get("spf_all"),
                s.get("has_dmarc"),
                s.get("dmarc_policy"),
                s.get("a_or_aaaa_listed"),
                s.get("mx_listed"),
                s.get("domain_listed"),
                s.get("tls_supported"),
                s.get("tls_ok"),
                s.get("tls_days_remaining"),
                r.get("error") or "",
            ]
        )

    filename = f"run_{runlog.id}.csv"
    return Response(
        out.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


def _overall_health_from_checklist(checks: list[dict] | None) -> str:
    if not checks:
        return "unknown"
    statuses = [c.get("status") for c in checks]
    if any(s == "bad" for s in statuses):
        return "attention"
    if any(s == "warn" for s in statuses):
        return "warn"
    if any(s == "unknown" for s in statuses):
        return "unknown"
    return "ok"


def _domains_page_context(q: str):
    dq = Domain.query
    if q:
        dq = dq.filter(Domain.name.ilike(f"%{q}%"))
    domains_list = dq.order_by(Domain.created_at.desc()).all()

    latest_runs = {}
    for d in domains_list:
        latest = (
            CheckRun.query.filter_by(domain_id=d.id)
            .order_by(CheckRun.started_at.desc())
            .limit(1)
            .first()
        )
        latest_runs[d.id] = latest

    latest_summaries = {}
    latest_summary_data = {}
    latest_health = {}
    for domain_id, run in latest_runs.items():
        parsed = _parse_result_json(getattr(run, "result_json", None)) if run else None
        checks = _checklist_from_result(parsed) if parsed else None
        latest_summaries[domain_id] = checks
        latest_summary_data[domain_id] = (parsed or {}).get("summary") if parsed else None
        if not run:
            latest_health[domain_id] = "unknown"
        elif run.status != "ok":
            latest_health[domain_id] = "attention"
        else:
            latest_health[domain_id] = _overall_health_from_checklist(checks)

    return {
        "domains": domains_list,
        "latest_runs": latest_runs,
        "latest_summaries": latest_summaries,
        "latest_summary_data": latest_summary_data,
        "latest_health": latest_health,
    }


@bp.get("/")
def index():
    if current_user.is_authenticated:
        return redirect(url_for("main.domains"))
    return redirect(url_for("main.login"))


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.domains"))

    needs_bootstrap = User.query.count() == 0
    if needs_bootstrap:
        return render_template("login.html", form=LoginForm(), needs_bootstrap=True)

    form = LoginForm()
    if form.validate_on_submit():
        username = (form.username.data or "").strip().lower()
        user = User.query.filter_by(username=username).first()
        if not user or not check_password_hash(user.password_hash, form.password.data):
            flash("Invalid username or password.", "danger")
            return redirect(url_for("main.login"))

        # 2FA check
        if pyotp and user.totp_secret:
            session["2fa_user_id"] = user.id
            return redirect(url_for("main.login_2fa"))

        login_user(user)

        # If 2FA is enforced but not yet set up, redirect to setup
        if user.totp_enforced and not user.totp_secret:
            return redirect(url_for("main.setup_2fa"))

        return redirect(url_for("main.domains"))

    return render_template("login.html", form=form, needs_bootstrap=False)


@bp.get("/logout")
@login_required
def logout():
    logout_user()
    flash("Logged out.", "success")
    return redirect(url_for("main.login"))


@bp.route("/login/2fa", methods=["GET", "POST"])
def login_2fa():
    user_id = session.get("2fa_user_id")
    if not user_id:
        return redirect(url_for("main.login"))
    user = User.query.get(user_id)
    if not user or not user.totp_secret:
        session.pop("2fa_user_id", None)
        return redirect(url_for("main.login"))

    if request.method == "POST":
        code = (request.form.get("code") or "").strip()
        if pyotp and pyotp.TOTP(user.totp_secret).verify(code, valid_window=1):
            session.pop("2fa_user_id", None)
            login_user(user)
            return redirect(url_for("main.domains"))
        else:
            flash("Invalid 2FA code. Please try again.", "danger")

    return render_template("login_2fa.html")


@bp.route("/account/2fa/setup", methods=["GET", "POST"])
@login_required
def setup_2fa():
    if not pyotp:
        flash("2FA is not available (pyotp not installed).", "danger")
        return redirect(url_for("main.domains"))

    if current_user.totp_secret:
        flash("2FA is already enabled.", "info")
        return redirect(url_for("main.account_2fa"))

    # Generate a new secret and store in session for verification
    if "2fa_setup_secret" not in session:
        session["2fa_setup_secret"] = pyotp.random_base32()

    secret = session["2fa_setup_secret"]
    totp = pyotp.TOTP(secret)
    provisioning_uri = totp.provisioning_uri(
        name=current_user.username,
        issuer_name="IT Tools"
    )

    if request.method == "POST":
        code = (request.form.get("code") or "").strip()
        if totp.verify(code, valid_window=1):
            current_user.totp_secret = secret
            db.session.commit()
            session.pop("2fa_setup_secret", None)
            flash("2FA enabled successfully.", "success")
            return redirect(url_for("main.domains"))
        else:
            flash("Invalid code. Please try again.", "danger")

    return render_template("setup_2fa.html", secret=secret, provisioning_uri=provisioning_uri)


@bp.route("/account/2fa", methods=["GET"])
@login_required
def account_2fa():
    return render_template("account_2fa.html")


@bp.route("/account/2fa/disable", methods=["POST"])
@login_required
def disable_2fa():
    if current_user.totp_enforced:
        flash("2FA is enforced on your account and cannot be disabled.", "warning")
        return redirect(url_for("main.account_2fa"))
    current_user.totp_secret = None
    db.session.commit()
    flash("2FA has been disabled.", "success")
    return redirect(url_for("main.account_2fa"))


@bp.post("/admin/users/<int:user_id>/enforce-2fa")
@login_required
def admin_enforce_2fa(user_id: int):
    _require_admin()
    user = User.query.get_or_404(user_id)
    user.totp_enforced = True
    db.session.commit()
    flash(f"2FA enforced for {user.username}.", "success")
    return redirect(url_for("main.admin_settings"))


@bp.post("/admin/users/<int:user_id>/unenforce-2fa")
@login_required
def admin_unenforce_2fa(user_id: int):
    _require_admin()
    user = User.query.get_or_404(user_id)
    user.totp_enforced = False
    db.session.commit()
    flash(f"2FA enforcement removed for {user.username}.", "success")
    return redirect(url_for("main.admin_settings"))


@bp.post("/admin/users/<int:user_id>/reset-2fa")
@login_required
def admin_reset_2fa(user_id: int):
    _require_admin()
    user = User.query.get_or_404(user_id)
    user.totp_secret = None
    db.session.commit()
    flash(f"2FA reset for {user.username}. They will need to set it up again.", "success")
    return redirect(url_for("main.admin_settings"))


def _require_admin():
    if not current_user.is_authenticated:
        abort(401)
    if not getattr(current_user, "is_admin", False):
        abort(403)


def _get_settings() -> AppSettings:
    s = AppSettings.query.order_by(AppSettings.id.asc()).first()
    if not s:
        s = AppSettings()
        db.session.add(s)
        db.session.commit()
    return s


@bp.route("/admin/users", methods=["GET", "POST"])
@login_required
def admin_users():
    _require_admin()

    form = AdminCreateUserForm()
    if form.validate_on_submit():
        username = (form.username.data or "").strip().lower()
        if User.query.filter_by(username=username).first():
            flash("That username already exists.", "warning")
            return redirect(url_for("main.admin_users"))

        user = User(
            username=username,
            password_hash=generate_password_hash(form.password.data),
            is_admin=bool(form.is_admin.data),
        )
        db.session.add(user)
        db.session.commit()
        flash("User created.", "success")
        return redirect(url_for("main.admin_users"))

    users = User.query.order_by(User.created_at.desc()).all()
    admin_count = User.query.filter_by(is_admin=True).count()
    return render_template(
        "admin_users.html",
        form=form,
        users=users,
        admin_count=admin_count,
    )


@bp.post("/admin/users/<int:user_id>/delete")
@login_required
def admin_delete_user(user_id: int):
    _require_admin()

    user = User.query.get_or_404(user_id)
    if user.id == current_user.id:
        flash("You can't delete your own account.", "danger")
        return redirect(url_for("main.admin_users"))

    if user.is_admin and User.query.filter_by(is_admin=True).count() <= 1:
        flash("You can't delete the last admin account.", "danger")
        return redirect(url_for("main.admin_users"))

    db.session.delete(user)
    db.session.commit()
    flash("User deleted.", "success")
    return redirect(url_for("main.admin_users"))


@bp.route("/admin/settings", methods=["GET", "POST"])
@login_required
def admin_settings():
    _require_admin()
    settings = _get_settings()
    form = AdminSettingsForm(obj=settings)

    if form.validate_on_submit():
        if form.smtp_use_ssl.data and form.smtp_use_starttls.data:
            flash("Enable either SSL or STARTTLS (not both).", "danger")
            return render_template("admin_settings.html", form=form)

        settings.smtp_host = (form.smtp_host.data or "").strip() or None
        settings.smtp_port = form.smtp_port.data
        settings.smtp_username = (form.smtp_username.data or "").strip() or None
        if form.smtp_password.data:
            settings.smtp_password = form.smtp_password.data
        settings.smtp_use_starttls = bool(form.smtp_use_starttls.data)
        settings.smtp_use_ssl = bool(form.smtp_use_ssl.data)
        settings.smtp_from_email = (form.smtp_from_email.data or "").strip() or None
        settings.notify_to_emails = (form.notify_to_emails.data or "").strip() or None

        settings.slack_enabled = bool(form.slack_enabled.data)
        if form.slack_webhook_url.data:
            settings.slack_webhook_url = form.slack_webhook_url.data

        if form.virustotal_api_key.data:
            settings.virustotal_api_key = form.virustotal_api_key.data

        settings.updated_at = datetime.utcnow()

        db.session.commit()
        flash("Settings saved.", "success")
        return redirect(url_for("main.admin_settings"))

    # User management data
    user_form = AdminCreateUserForm()
    users = User.query.order_by(User.created_at.desc()).all()
    admin_count = User.query.filter_by(is_admin=True).count()

    return render_template(
        "admin_settings.html",
        form=form,
        user_form=user_form,
        users=users,
        admin_count=admin_count,
    )


@bp.route("/admin/schedule", methods=["GET", "POST"])
@login_required
def admin_schedule():
    _require_admin()
    settings = _get_settings()
    form = ScheduleForm(obj=settings)
    admin_action_form = AdminActionForm()
    scheduler_runs = SchedulerRun.query.order_by(SchedulerRun.started_at.desc()).limit(20).all()

    if form.validate_on_submit():
        was_enabled = bool(settings.schedule_enabled)
        settings.schedule_enabled = bool(form.schedule_enabled.data)
        settings.schedule_interval_minutes = int(form.schedule_interval_minutes.data or 60)
        settings.updated_at = datetime.utcnow()
        db.session.commit()

        if (not was_enabled) and settings.schedule_enabled:
            app = current_app._get_current_object()
            if not trigger_manual_cycle(app):
                flash("Schedule enabled, but a run is already in progress.", "warning")
            else:
                flash("Schedule enabled. Initial run started.", "success")
        else:
            flash("Schedule updated.", "success")

        return redirect(url_for("main.admin_schedule"))

    return render_template(
        "admin_schedule.html",
        form=form,
        admin_action_form=admin_action_form,
        scheduler_runs=scheduler_runs,
        settings=settings,
    )


@bp.route("/domains", methods=["GET", "POST"])
@login_required
def domains():
    form = AddDomainForm()
    manual_form = ManualCheckForm()
    import_form = ImportDomainsForm()

    if form.validate_on_submit():
        nxt = _safe_next_url(request.form.get("next") or request.args.get("next"))
        normalized = normalize_domain(form.domain.data or "")
        if not is_valid_domain(normalized):
            flash("Invalid domain.", "danger")
            return redirect(nxt or url_for("main.domains"))

        exists = Domain.query.filter_by(name=normalized).first()
        if exists:
            flash("That domain is already in your list.", "warning")
            return redirect(nxt or url_for("main.domains"))

        d = Domain(name=normalized)
        db.session.add(d)
        db.session.commit()
        flash("Domain added.", "success")
        return redirect(nxt or url_for("main.domains"))

    q = (request.args.get("q") or "").strip()

    ctx_all = _domains_page_context("")
    domains_list_all = ctx_all.get("domains") or []
    latest_runs_map = ctx_all.get("latest_runs") or {}
    latest_health_map = ctx_all.get("latest_health") or {}
    active_run = _active_scheduler_run()
    quick_checks: list[QuickCheck] = []
    try:
        quick_checks = (
            QuickCheck.query.filter_by(user_id=current_user.id)
            .order_by(QuickCheck.created_at.desc())
            .limit(50)
            .all()
        )
    except Exception:
        quick_checks = []

    quick_check_rows: list[dict] = []
    try:
        for qc in quick_checks:
            parsed = _parse_result_json(qc.result_json)
            summary = (parsed or {}).get("summary") or {}
            checks = _checklist_from_result(parsed) if parsed else None
            overall = _overall_health_from_checklist(checks)

            tls_supported = summary.get("tls_supported")
            tls_ok = summary.get("tls_ok")
            tls_days = summary.get("tls_days_remaining")
            if tls_supported:
                if tls_ok:
                    tls_state = "warn" if isinstance(tls_days, int) and tls_days <= 30 else "ok"
                else:
                    tls_state = "bad"
            else:
                tls_state = "unknown"

            dnsbl_listed = summary.get("a_or_aaaa_listed") or summary.get("mx_listed")
            if dnsbl_listed is True:
                dnsbl_state = "bad"
            elif dnsbl_listed is False:
                dnsbl_state = "ok"
            else:
                dnsbl_state = "unknown"

            domain_listed = summary.get("domain_listed")
            if domain_listed is True:
                domainbl_state = "bad"
            elif domain_listed is False:
                domainbl_state = "ok"
            else:
                domainbl_state = "unknown"

            qc_summary = {
                "has_mx": summary.get("has_mx"),
                "has_spf": summary.get("has_spf"),
                "has_dmarc": summary.get("has_dmarc"),
                "dnsbl": dnsbl_state,
                "domainbl": domainbl_state,
                "tls": tls_state,
                "tls_days": tls_days,
            }
            quick_check_rows.append(
                {
                    "qc": qc,
                    "overall": overall,
                    "summary": qc_summary,
                }
            )
    except Exception:
        quick_check_rows = [{"qc": qc, "overall": "unknown", "summary": {}} for qc in quick_checks]
    last_run = None
    if not active_run:
        try:
            last_run = (
                SchedulerRun.query.filter(SchedulerRun.status != "running")
                .order_by(SchedulerRun.started_at.desc())
                .first()
            )
        except Exception:
            last_run = None
    has_running = False
    try:
        has_running = CheckRun.query.filter(
            CheckRun.status == "running",
            CheckRun.finished_at.is_(None),
        ).count() > 0
    except Exception:
        has_running = False

    stats = {
        "total": len(domains_list_all),
        "ok": 0,
        "warn": 0,
        "attention": 0,
        "unknown": 0,
        "not_checked": 0,
    }
    try:
        for d in domains_list_all:
            did = getattr(d, "id", None)
            run = latest_runs_map.get(did)
            if not run:
                stats["not_checked"] += 1
                continue

            h = latest_health_map.get(did) or "unknown"
            if h == "ok":
                stats["ok"] += 1
            elif h == "warn":
                stats["warn"] += 1
            elif h == "attention":
                stats["attention"] += 1
            else:
                stats["unknown"] += 1
    except Exception:
        pass

    return render_template(
        "domains.html",
        form=form,
        manual_form=manual_form,
        import_form=import_form,
        hide_navbar=True,
        full_bleed=True,
        q=q,
        active_run=active_run,
        last_run=last_run,
        has_running=has_running,
        quick_checks=quick_checks,
        quick_check_rows=quick_check_rows,
        stats=stats,
        domains_total=len(domains_list_all),
    )


TOOLS_REGISTRY = [
    {"id": "nslookup",   "label": "NSLookup",        "desc": "Query DNS records for any domain",           "icon": "search",          "color": "#3b82f6"},
    {"id": "ping",       "label": "Ping",             "desc": "Test host reachability and latency",         "icon": "activity",        "color": "#22c55e"},
    {"id": "traceroute", "label": "Traceroute",       "desc": "Trace the network path to a host",           "icon": "git-branch",      "color": "#f59e0b"},
    {"id": "headers",    "label": "HTTP Headers",     "desc": "Inspect HTTP response headers",              "icon": "file-text",       "color": "#8b5cf6"},
    {"id": "whois",      "label": "Whois",            "desc": "Look up domain registration details",        "icon": "info",            "color": "#06b6d4"},
    {"id": "portscan",   "label": "Port Scan",        "desc": "Scan common ports on a host",                "icon": "shield",          "color": "#ef4444"},
    {"id": "dnsprop",    "label": "DNS Propagation",  "desc": "Check DNS propagation across resolvers",     "icon": "globe",           "color": "#6366f1"},
    {"id": "mtr",        "label": "MTR",              "desc": "Combined traceroute and ping diagnostic",    "icon": "trending-up",     "color": "#14b8a6"},
    {"id": "smtptest",   "label": "SMTP Test",        "desc": "Test SMTP server connectivity and TLS",      "icon": "mail",            "color": "#f97316"},
    {"id": "spfdkim",    "label": "SPF/DKIM/DMARC",   "desc": "Validate email authentication records",      "icon": "check-circle",    "color": "#10b981"},
    {"id": "emaildeliv", "label": "Email Deliverability", "desc": "Test if an email address is deliverable", "icon": "send",            "color": "#ec4899"},
    {"id": "geoip",      "label": "IP Geolocation",   "desc": "Look up geographic location of an IP",       "icon": "map-pin",         "color": "#e11d48"},
    {"id": "reversedns", "label": "Reverse DNS",      "desc": "Find hostnames associated with an IP",       "icon": "corner-up-left",  "color": "#64748b"},
    {"id": "virustotal", "label": "VirusTotal",       "desc": "Scan domains, IPs, URLs and file hashes",     "icon": "shield",          "color": "#394eff"},
    {"id": "dataconv",   "label": "Data Converter",   "desc": "Convert between data size units (MB, GB, TB…)", "icon": "hard-drive",   "color": "#0ea5e9"},
    {"id": "qrcode",     "label": "QR Code Generator", "desc": "Generate QR codes for links, WiFi, text and more", "icon": "maximize", "color": "#1e293b"},
    {"id": "passhash",   "label": "Password / Hash",  "desc": "Generate passwords and compute hashes",      "icon": "key",             "color": "#a855f7"},
]
TOOLS_BY_ID = {t["id"]: t for t in TOOLS_REGISTRY}


@bp.get("/tools")
@login_required
def tools():
    return render_template("tools.html", title="Tools", tools=TOOLS_REGISTRY)


@bp.get("/tools/<tool_id>")
@login_required
def tool_page(tool_id):
    tool = TOOLS_BY_ID.get(tool_id)
    if not tool:
        abort(404)
    return render_template("tool_page.html", title=tool["label"], tool=tool, tools=TOOLS_REGISTRY)


@bp.get("/domains/all")
@login_required
def domains_all():
    form = AddDomainForm()
    manual_form = ManualCheckForm()
    import_form = ImportDomainsForm()
    q = (request.args.get("q") or "").strip()
    ctx = _domains_page_context(q)
    domains_list = ctx.get("domains") or []
    latest_runs = ctx.get("latest_runs") or {}
    latest_health = ctx.get("latest_health") or {}
    latest_summary_data = ctx.get("latest_summary_data") or {}

    status_f = (request.args.get("status") or "").strip().lower()
    health_f = (request.args.get("health") or "").strip().lower()
    mx_f = (request.args.get("mx") or "").strip().lower()
    spf_f = (request.args.get("spf") or "").strip().lower()
    dmarc_f = (request.args.get("dmarc") or "").strip().lower()
    dnsbl_f = (request.args.get("dnsbl") or "").strip().lower()
    domainbl_f = (request.args.get("domainbl") or "").strip().lower()
    tls_f = (request.args.get("tls") or "").strip().lower()
    sort = (request.args.get("sort") or "domain").strip().lower()
    direction = (request.args.get("dir") or "asc").strip().lower()
    if direction not in ("asc", "desc"):
        direction = "asc"

    rows: list[dict] = []
    for d in domains_list:
        run = latest_runs.get(d.id)
        summary = latest_summary_data.get(d.id) or {}
        health = latest_health.get(d.id) or "unknown"

        dnsbl_listed = bool(summary.get("a_or_aaaa_listed") or summary.get("mx_listed"))
        domain_listed = summary.get("domain_listed")
        tls_supported = summary.get("tls_supported")
        tls_ok = summary.get("tls_ok")

        if tls_supported:
            tls_state = "ok" if tls_ok else "error"
        else:
            tls_state = "na"

        rows.append(
            {
                "domain": d,
                "run": run,
                "run_id": run.id if run else None,
                "status": (run.status if run else "not_checked"),
                "health": health,
                "summary": summary,
                "mx": bool(summary.get("has_mx")),
                "spf": bool(summary.get("has_spf")),
                "dmarc": bool(summary.get("has_dmarc")),
                "dnsbl": ("listed" if dnsbl_listed else "clean"),
                "domainbl": (
                    "listed" if domain_listed is True else "clean" if domain_listed is False else "unknown"
                ),
                "tls": tls_state,
            }
        )

    def keep_row(r: dict) -> bool:
        if status_f:
            if status_f == "ok" and r.get("status") != "ok":
                return False
            if status_f == "error" and r.get("status") == "ok":
                return False
            if status_f == "not_checked" and r.get("status") != "not_checked":
                return False

        if health_f and r.get("health") != health_f:
            return False

        def yn_match(val: bool, flt: str) -> bool:
            if flt == "yes":
                return bool(val)
            if flt == "no":
                return not bool(val)
            return True

        if mx_f and not yn_match(bool(r.get("mx")), mx_f):
            return False
        if spf_f and not yn_match(bool(r.get("spf")), spf_f):
            return False
        if dmarc_f and not yn_match(bool(r.get("dmarc")), dmarc_f):
            return False

        if dnsbl_f and r.get("dnsbl") != dnsbl_f:
            return False
        if domainbl_f and r.get("domainbl") != domainbl_f:
            return False
        if tls_f and r.get("tls") != tls_f:
            return False
        return True

    rows = [r for r in rows if keep_row(r)]

    def sort_key(r: dict):
        if sort == "domain":
            return (str(getattr(r.get("domain"), "name", "")),)
        if sort == "status":
            return (str(r.get("status") or ""), str(getattr(r.get("domain"), "name", "")))
        if sort == "health":
            return (str(r.get("health") or ""), str(getattr(r.get("domain"), "name", "")))
        if sort == "mx":
            return (0 if r.get("mx") else 1, str(getattr(r.get("domain"), "name", "")))
        if sort == "spf":
            return (0 if r.get("spf") else 1, str(getattr(r.get("domain"), "name", "")))
        if sort == "dmarc":
            return (0 if r.get("dmarc") else 1, str(getattr(r.get("domain"), "name", "")))
        if sort == "dnsbl":
            return (str(r.get("dnsbl") or ""), str(getattr(r.get("domain"), "name", "")))
        if sort == "domainbl":
            return (str(r.get("domainbl") or ""), str(getattr(r.get("domain"), "name", "")))
        if sort == "tls":
            return (str(r.get("tls") or ""), str(getattr(r.get("domain"), "name", "")))
        return (str(getattr(r.get("domain"), "name", "")),)

    rows = sorted(rows, key=sort_key, reverse=(direction == "desc"))

    quick_checks: list[QuickCheck] = []
    try:
        quick_checks = (
            QuickCheck.query.filter_by(user_id=current_user.id)
            .order_by(QuickCheck.created_at.desc())
            .limit(50)
            .all()
        )
    except Exception:
        quick_checks = []

    quick_check_rows: list[dict] = []
    try:
        for qc in quick_checks:
            parsed = _parse_result_json(qc.result_json)
            summary = (parsed or {}).get("summary") or {}
            checks = _checklist_from_result(parsed) if parsed else None
            overall = _overall_health_from_checklist(checks)

            tls_supported = summary.get("tls_supported")
            tls_ok = summary.get("tls_ok")
            tls_days = summary.get("tls_days_remaining")
            if tls_supported:
                if tls_ok:
                    tls_state = "warn" if isinstance(tls_days, int) and tls_days <= 30 else "ok"
                else:
                    tls_state = "bad"
            else:
                tls_state = "unknown"

            dnsbl_listed = summary.get("a_or_aaaa_listed") or summary.get("mx_listed")
            if dnsbl_listed is True:
                dnsbl_state = "bad"
            elif dnsbl_listed is False:
                dnsbl_state = "ok"
            else:
                dnsbl_state = "unknown"

            domain_listed = summary.get("domain_listed")
            if domain_listed is True:
                domainbl_state = "bad"
            elif domain_listed is False:
                domainbl_state = "ok"
            else:
                domainbl_state = "unknown"

            qc_summary = {
                "has_mx": summary.get("has_mx"),
                "has_spf": summary.get("has_spf"),
                "has_dmarc": summary.get("has_dmarc"),
                "dnsbl": dnsbl_state,
                "domainbl": domainbl_state,
                "tls": tls_state,
                "tls_days": tls_days,
            }
            quick_check_rows.append(
                {
                    "qc": qc,
                    "overall": overall,
                    "summary": qc_summary,
                }
            )
    except Exception:
        quick_check_rows = [{"qc": qc, "overall": "unknown", "summary": {}} for qc in quick_checks]

    # Schedule data for admin users
    schedule_form = None
    schedule_action_form = None
    scheduler_runs = []
    if getattr(current_user, "is_admin", False):
        settings = _get_settings()
        schedule_form = ScheduleForm(obj=settings)
        schedule_action_form = AdminActionForm()
        scheduler_runs = SchedulerRun.query.order_by(SchedulerRun.started_at.desc()).limit(10).all()

    # Stats + active/last run (same as dashboard)
    ctx_all = _domains_page_context("")
    domains_list_all = ctx_all.get("domains") or []
    latest_runs_map = ctx_all.get("latest_runs") or {}
    latest_health_map = ctx_all.get("latest_health") or {}
    active_run = _active_scheduler_run()
    last_run = None
    if not active_run:
        try:
            last_run = (
                SchedulerRun.query.filter(SchedulerRun.status != "running")
                .order_by(SchedulerRun.started_at.desc())
                .first()
            )
        except Exception:
            last_run = None

    stats = {
        "total": len(domains_list_all),
        "ok": 0,
        "warn": 0,
        "attention": 0,
        "unknown": 0,
        "not_checked": 0,
    }
    try:
        for d in domains_list_all:
            did = getattr(d, "id", None)
            run = latest_runs_map.get(did)
            if not run:
                stats["not_checked"] += 1
                continue
            h = latest_health_map.get(did) or "unknown"
            if h == "ok":
                stats["ok"] += 1
            elif h == "warn":
                stats["warn"] += 1
            elif h == "attention":
                stats["attention"] += 1
            else:
                stats["unknown"] += 1
    except Exception:
        pass

    return render_template(
        "domains_all.html",
        form=form,
        manual_form=manual_form,
        import_form=import_form,
        q=q,
        rows=rows,
        status=status_f,
        health=health_f,
        mx=mx_f,
        spf=spf_f,
        dmarc=dmarc_f,
        dnsbl=dnsbl_f,
        domainbl=domainbl_f,
        tls=tls_f,
        sort=sort,
        direction=direction,
        quick_checks=quick_checks,
        quick_check_rows=quick_check_rows,
        schedule_form=schedule_form,
        schedule_action_form=schedule_action_form,
        scheduler_runs=scheduler_runs,
        stats=stats,
        active_run=active_run,
        last_run=last_run,
    )


@bp.post("/domains/import")
@login_required
def import_domains():
    form = AddDomainForm()
    manual_form = ManualCheckForm()
    import_form = ImportDomainsForm()
    nxt = _safe_next_url(request.form.get("next") or request.args.get("next"))

    if not import_form.validate_on_submit():
        flash("Please upload a valid .txt file.", "danger")
        return redirect(nxt or url_for("main.domains"))

    fs = import_form.file.data
    if not fs:
        flash("No file uploaded.", "danger")
        return redirect(nxt or url_for("main.domains"))

    try:
        raw = fs.stream.read(512 * 1024)
    except Exception:
        flash("Unable to read upload.", "danger")
        return redirect(nxt or url_for("main.domains"))

    try:
        text = raw.decode("utf-8", errors="replace")
    except Exception:
        text = str(raw)

    candidates: list[str] = []
    invalid: list[str] = []

    for line in text.splitlines():
        v = (line or "").strip()
        if not v:
            continue
        if v.startswith("#"):
            continue
        normalized = normalize_domain(v)
        if not is_valid_domain(normalized):
            invalid.append(v)
            continue
        candidates.append(normalized)

    seen: set[str] = set()
    unique: list[str] = []
    for d in candidates:
        if d in seen:
            continue
        seen.add(d)
        unique.append(d)

    if not unique:
        if invalid:
            flash(f"No valid domains found. Invalid lines: {len(invalid)}.", "warning")
        else:
            flash("No domains found in file.", "warning")
        return redirect(nxt or url_for("main.domains"))

    existing = {
        r[0]
        for r in db.session.query(Domain.name)
        .filter(Domain.name.in_(unique))
        .all()
    }

    to_add = [d for d in unique if d not in existing]
    skipped = len(unique) - len(to_add)

    try:
        if to_add:
            db.session.add_all([Domain(name=d) for d in to_add])
            db.session.commit()
    except Exception:
        db.session.rollback()
        flash("Import failed while saving domains.", "danger")
        return redirect(nxt or url_for("main.domains"))

    msg = f"Import complete. Added {len(to_add)}, skipped {skipped}."
    if invalid:
        msg += f" Invalid {len(invalid)}."
    flash(msg, "success")
    return redirect(nxt or url_for("main.domains"))


@bp.post("/admin/schedule/run-now")
@login_required
def admin_schedule_run_now():
    _require_admin()
    form = AdminActionForm()
    if not form.validate_on_submit():
        flash("Invalid request.", "danger")
        return redirect(url_for("main.admin_schedule"))

    app = current_app._get_current_object()
    if not trigger_manual_cycle(app):
        flash("A scheduled run is already in progress.", "warning")
        return redirect(url_for("main.admin_schedule"))

    flash("Scheduled run started.", "success")
    return redirect(url_for("main.admin_schedule"))


@bp.post("/check/manual")
@login_required
def manual_check():
    manual_form = ManualCheckForm()
    form = AddDomainForm()
    import_form = ImportDomainsForm()
    q = (request.args.get("q") or "").strip()
    ctx = _domains_page_context(q)
    active_run = _active_scheduler_run()


    manual_domain = ""
    manual_result = None
    manual_error = None
    manual_checklist = None

    if manual_form.validate_on_submit():
        manual_domain = normalize_domain(manual_form.domain.data)
        if not is_valid_domain(manual_domain):
            manual_error = "Please enter a valid domain (example: example.com)."
        else:
            try:
                manual_result = run_domain_checks(manual_domain)
                manual_checklist = _checklist_from_result(manual_result)
            except Exception as e:
                manual_error = str(e)
    else:
        manual_error = "Please enter a domain."

    if not manual_domain or manual_error and manual_result is None:
        flash(manual_error or "Unable to run quick check.", "danger")
        return redirect(url_for("main.domains", q=q))

    qc = QuickCheck(user_id=current_user.id, domain=manual_domain)
    if manual_result is not None:
        qc.status = "ok"
        qc.result_json = dumps_result(manual_result)
    else:
        qc.status = "error"
        qc.error = manual_error or "Quick check failed."

    try:
        db.session.add(qc)
        db.session.commit()
    except Exception:
        db.session.rollback()
        flash("Quick check failed while saving history.", "danger")
        return redirect(url_for("main.domains", q=q))

    flash("Quick check saved to history.", "success" if qc.status == "ok" else "warning")
    return redirect(url_for("main.domains", q=q))


@bp.get("/quick-checks/<int:qc_id>")
@login_required
def quick_check_detail(qc_id: int):
    qc = QuickCheck.query.filter_by(id=qc_id, user_id=current_user.id).first_or_404()
    parsed = _parse_result_json(qc.result_json)
    checklist = _checklist_from_result(parsed) if parsed else None

    run = SimpleNamespace(
        id=qc.id,
        status=qc.status,
        started_at=qc.created_at,
        finished_at=None,
        error=qc.error,
        domain=SimpleNamespace(name=qc.domain),
    )
    return render_template(
        "run_detail.html",
        run=run,
        checklist=checklist,
        result=parsed,
        run_kind="quick",
        title=f"Quick check #{qc.id}",
    )


@bp.get("/results")
@login_required
def results():
    flash("Results history is disabled (the app keeps only the latest check per domain).", "info")
    return redirect(url_for("main.domains"))


@bp.get("/api/active-run")
@login_required
def api_active_run():
    active_run = _active_scheduler_run()

    has_running = False
    try:
        has_running = (
            CheckRun.query.filter(
                CheckRun.status == "running",
                CheckRun.finished_at.is_(None),
            ).count()
            > 0
        )
    except Exception:
        has_running = False

    if not active_run:
        return jsonify({"active": False, "has_running": has_running})

    total = int(active_run.domains_total or 0)
    done = int((active_run.domains_ok or 0) + (active_run.domains_error or 0))
    pct = int((done * 100) // total) if total > 0 else 0
    pct = max(0, min(100, pct))

    return jsonify(
        {
            "active": True,
            "has_running": has_running,
            "run": {
                "id": active_run.id,
                "status": active_run.status,
                "source": active_run.source,
                "domains_total": total,
                "domains_ok": int(active_run.domains_ok or 0),
                "domains_error": int(active_run.domains_error or 0),
                "done": done,
                "pct": pct,
            },
        }
    )


@bp.get("/api/favorites")
@login_required
def api_get_favorites():
    favs = UserFavorite.query.filter_by(user_id=current_user.id).all()
    return jsonify({"ok": True, "favorites": [f.tool_id for f in favs]})


@bp.post("/api/favorites")
@login_required
def api_set_favorites():
    data = request.get_json(silent=True) or {}
    tool_id = (data.get("tool_id") or "").strip()
    action = (data.get("action") or "toggle").strip()

    if not tool_id:
        return jsonify({"ok": False, "error": "Missing tool_id."}), 400

    existing = UserFavorite.query.filter_by(user_id=current_user.id, tool_id=tool_id).first()

    if action == "remove" or (action == "toggle" and existing):
        if existing:
            db.session.delete(existing)
            db.session.commit()
        return jsonify({"ok": True, "favorited": False})
    else:
        if not existing:
            db.session.add(UserFavorite(user_id=current_user.id, tool_id=tool_id))
            db.session.commit()
        return jsonify({"ok": True, "favorited": True})


@bp.get("/api/password-history")
@login_required
def api_password_history():
    entries = (
        PasswordHistory.query
        .filter_by(user_id=current_user.id)
        .order_by(PasswordHistory.created_at.desc())
        .limit(50)
        .all()
    )
    return jsonify({
        "ok": True,
        "history": [
            {
                "id": e.id,
                "password": e.password,
                "mode": e.mode,
                "length": e.length,
                "created_at": e.created_at.strftime("%Y-%m-%d %H:%M:%S") if e.created_at else None,
            }
            for e in entries
        ],
    })


@bp.delete("/api/password-history")
@login_required
def api_clear_password_history():
    PasswordHistory.query.filter_by(user_id=current_user.id).delete()
    db.session.commit()
    return jsonify({"ok": True})


@bp.delete("/api/password-history/<int:entry_id>")
@login_required
def api_delete_password_history_entry(entry_id: int):
    entry = PasswordHistory.query.filter_by(id=entry_id, user_id=current_user.id).first()
    if entry:
        db.session.delete(entry)
        db.session.commit()
    return jsonify({"ok": True})


@bp.get("/api/nslookup")
@login_required
def api_nslookup():
    if dns is None:
        return jsonify({"ok": False, "error": "dnspython is not installed."}), 400

    raw_domain = (request.args.get("domain") or "").strip()
    qtype = (request.args.get("type") or "ALL").strip().upper()
    ALLOWED_TYPES = ("ALL", "A", "AAAA", "MX", "NS", "TXT", "CNAME", "SOA", "CAA", "SRV", "PTR")
    if qtype not in ALLOWED_TYPES:
        qtype = "ALL"

    domain = normalize_domain(raw_domain)
    if not is_valid_domain(domain):
        return jsonify({"ok": False, "error": "Please enter a valid domain."}), 400

    resolver = dns.resolver.Resolver(configure=True)
    resolver.timeout = 2.0
    resolver.lifetime = 4.0

    def _reverse_ptr(ip_str):
        """Reverse-DNS (PTR) lookup for an IP address."""
        try:
            rev_name = dns.reversename.from_address(ip_str)
            ptr_res = resolver.resolve(rev_name, "PTR")
            return str(list(ptr_res)[0]).strip().rstrip(".")
        except Exception:
            return None

    def _resolve_txt(domain_name):
        answers = []
        try:
            res = resolver.resolve(domain_name, "TXT")
            for rdata in res:
                parts = []
                for s in getattr(rdata, "strings", []) or []:
                    try:
                        parts.append(s.decode("utf-8", errors="replace"))
                    except Exception:
                        parts.append(str(s))
                answers.append("".join(parts).strip() if parts else str(rdata).strip())
            ttl = getattr(getattr(res, "rrset", None), "ttl", None)
            return answers, ttl
        except Exception:
            return [], None

    def _resolve_mx(domain_name):
        mx_hosts = []
        answers = []
        try:
            res = resolver.resolve(domain_name, "MX")
            ttl = getattr(getattr(res, "rrset", None), "ttl", None)
            for rdata in res:
                pref = getattr(rdata, "preference", None)
                exch = getattr(rdata, "exchange", None)
                host = str(exch or rdata).strip().rstrip(".")
                row = {
                    "preference": int(pref) if isinstance(pref, int) else None,
                    "host": host,
                    "a": [],
                    "aaaa": [],
                    "ptr": [],
                }
                try:
                    a = resolver.resolve(host, "A")
                    row["a"] = sorted({str(x).strip() for x in a})
                except Exception:
                    row["a"] = []
                try:
                    aaaa = resolver.resolve(host, "AAAA")
                    row["aaaa"] = sorted({str(x).strip() for x in aaaa})
                except Exception:
                    row["aaaa"] = []
                # Reverse DNS for each IP
                ptr_results = []
                for ip in row["a"] + row["aaaa"]:
                    ptr_name = _reverse_ptr(ip)
                    if ptr_name:
                        ptr_results.append({"ip": ip, "ptr": ptr_name})
                row["ptr"] = ptr_results
                mx_hosts.append(row)
                if row.get("preference") is not None:
                    answers.append(f"{row.get('preference')} {host}")
                else:
                    answers.append(host)
            return mx_hosts, answers, ttl
        except Exception:
            return [], [], None

    def _resolve_soa(domain_name):
        answers = []
        soa_info = None
        try:
            res = resolver.resolve(domain_name, "SOA")
            ttl = getattr(getattr(res, "rrset", None), "ttl", None)
            for rdata in res:
                soa_info = {
                    "mname": str(getattr(rdata, "mname", "")).rstrip("."),
                    "rname": str(getattr(rdata, "rname", "")).rstrip("."),
                    "serial": getattr(rdata, "serial", None),
                    "refresh": getattr(rdata, "refresh", None),
                    "retry": getattr(rdata, "retry", None),
                    "expire": getattr(rdata, "expire", None),
                    "minimum": getattr(rdata, "minimum", None),
                }
                answers.append(str(rdata).strip())
            return answers, ttl, soa_info
        except Exception:
            return [], None, None

    def _resolve_simple(domain_name, rtype):
        try:
            res = resolver.resolve(domain_name, rtype)
            ttl = getattr(getattr(res, "rrset", None), "ttl", None)
            return [str(r).strip() for r in res], ttl
        except Exception:
            return [], None

    t0 = time.perf_counter()

    if qtype == "ALL":
        all_types = ["A", "AAAA", "MX", "NS", "TXT", "CNAME", "SOA", "CAA", "SRV"]
        sections = []
        for rt in all_types:
            section = {"type": rt, "answers": [], "ttl": None, "mx_hosts": None, "soa_info": None}
            if rt == "TXT":
                ans, ttl = _resolve_txt(domain)
                section["answers"] = ans
                section["ttl"] = ttl
            elif rt == "MX":
                mx_hosts, ans, ttl = _resolve_mx(domain)
                section["answers"] = ans
                section["mx_hosts"] = mx_hosts
                section["ttl"] = ttl
            elif rt == "SOA":
                ans, ttl, soa_info = _resolve_soa(domain)
                section["answers"] = ans
                section["ttl"] = ttl
                section["soa_info"] = soa_info
            else:
                ans, ttl = _resolve_simple(domain, rt)
                section["answers"] = ans
                section["ttl"] = ttl
            if section["answers"]:
                sections.append(section)
        ms = int((time.perf_counter() - t0) * 1000)
        return jsonify({
            "ok": True,
            "domain": domain,
            "type": "ALL",
            "duration_ms": ms,
            "sections": sections,
        })

    # Single type query
    answers: list[str] = []
    ttl = None
    mx_hosts: list[dict] = []
    soa_info = None
    error = None

    try:
        if qtype == "TXT":
            answers, ttl = _resolve_txt(domain)
        elif qtype == "MX":
            mx_hosts, answers, ttl = _resolve_mx(domain)
        elif qtype == "SOA":
            answers, ttl, soa_info = _resolve_soa(domain)
        else:
            answers, ttl = _resolve_simple(domain, qtype)
    except Exception as e:
        error = str(e)

    ms = int((time.perf_counter() - t0) * 1000)

    if error and not answers:
        return jsonify({
            "ok": False,
            "domain": domain,
            "type": qtype,
            "answers": [],
            "ttl": None,
            "duration_ms": ms,
            "error": error,
        }), 200

    answers = [a for a in answers if a]
    result = {
        "ok": True,
        "domain": domain,
        "type": qtype,
        "answers": answers,
        "ttl": ttl,
        "duration_ms": ms,
        "mx_hosts": mx_hosts if qtype == "MX" else None,
        "soa_info": soa_info if qtype == "SOA" else None,
    }
    return jsonify(result)


@bp.get("/api/ping")
@login_required
def api_ping():
    raw = (request.args.get("host") or "").strip()
    host = normalize_domain(raw)
    if not host:
        return jsonify({"ok": False, "error": "Please enter a valid host."}), 400
    count = min(int(request.args.get("count") or 4), 10)
    continuous = count == 0

    def generate():
        try:
            cmd = ["ping", "-W", "3", host]
            if not continuous:
                cmd = ["ping", "-c", str(count), "-W", "3", host]
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, bufsize=1,
            )
            for line in iter(proc.stdout.readline, ""):
                stripped = line.rstrip("\n")
                if stripped:
                    yield f"data: {json.dumps({'type': 'line', 'text': stripped})}\n\n"
            proc.wait(timeout=30 if not continuous else 5)
            yield f"data: {json.dumps({'type': 'done', 'exit_code': proc.returncode})}\n\n"
        except subprocess.TimeoutExpired:
            proc.kill()
            yield f"data: {json.dumps({'type': 'done', 'exit_code': 0})}\n\n"
        except GeneratorExit:
            proc.kill()
        except Exception as e:
            yield f"data: {json.dumps({'type': 'error', 'text': str(e)})}\n\n"

    return Response(generate(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@bp.get("/api/traceroute")
@login_required
def api_traceroute():
    raw = (request.args.get("host") or "").strip()
    host = normalize_domain(raw)
    if not host:
        return jsonify({"ok": False, "error": "Please enter a valid host."}), 400
    max_hops = min(int(request.args.get("max_hops") or 20), 30)

    def generate():
        try:
            proc = subprocess.Popen(
                ["traceroute", "-m", str(max_hops), "-w", "2", host],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, bufsize=1,
            )
            for line in iter(proc.stdout.readline, ""):
                stripped = line.rstrip("\n")
                if stripped:
                    yield f"data: {json.dumps({'type': 'line', 'text': stripped})}\n\n"
            proc.wait(timeout=60)
            yield f"data: {json.dumps({'type': 'done', 'exit_code': proc.returncode})}\n\n"
        except FileNotFoundError:
            yield f"data: {json.dumps({'type': 'error', 'text': 'traceroute command not found on server.'})}\n\n"
        except Exception as e:
            yield f"data: {json.dumps({'type': 'error', 'text': str(e)})}\n\n"

    return Response(generate(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@bp.get("/api/httpheaders")
@login_required
def api_http_headers():
    import urllib.request
    import urllib.error
    import ssl

    raw_url = (request.args.get("url") or "").strip()
    if not raw_url:
        return jsonify({"ok": False, "error": "Please enter a URL."}), 400
    if not raw_url.startswith(("http://", "https://")):
        raw_url = "https://" + raw_url

    try:
        ctx = ssl.create_default_context()
        req = urllib.request.Request(raw_url, method="HEAD")
        req.add_header("User-Agent", "DomainCheck/1.0")
        t0 = time.perf_counter()
        with urllib.request.urlopen(req, timeout=10, context=ctx) as resp:
            ms = int((time.perf_counter() - t0) * 1000)
            headers = dict(resp.headers.items())
            return jsonify({
                "ok": True,
                "url": raw_url,
                "status": resp.status,
                "reason": resp.reason,
                "headers": headers,
                "duration_ms": ms,
            })
    except urllib.error.HTTPError as e:
        headers = dict(e.headers.items()) if e.headers else {}
        return jsonify({
            "ok": True,
            "url": raw_url,
            "status": e.code,
            "reason": str(e.reason),
            "headers": headers,
            "duration_ms": 0,
        })
    except Exception as e:
        return jsonify({"ok": False, "url": raw_url, "error": str(e)}), 200


@bp.get("/api/whois")
@login_required
def api_whois():
    raw = (request.args.get("domain") or "").strip()
    domain = normalize_domain(raw)
    if not domain:
        return jsonify({"ok": False, "error": "Please enter a valid domain."}), 400
    try:
        proc = subprocess.run(
            ["whois", domain],
            capture_output=True, text=True, timeout=15,
        )
        output = (proc.stdout or "").strip()
        if not output:
            output = (proc.stderr or "").strip() or "No WHOIS data returned."

        important_keys = {
            "domain name", "registrar", "registrar url", "registrar whois server",
            "creation date", "updated date", "registry expiry date", "expiry date",
            "registrant organization", "registrant country", "registrant state/province",
            "registrant name", "registrant email",
            "admin email", "tech email",
            "name server", "dnssec",
            "domain status",
        }
        parsed: dict[str, list[str]] = {}
        for line in output.splitlines():
            if ":" not in line:
                continue
            key_raw, _, val = line.partition(":")
            key = key_raw.strip()
            val = val.strip()
            if not key or not val:
                continue
            if key.lower() in important_keys:
                parsed.setdefault(key, []).append(val)

        return jsonify({
            "ok": True,
            "domain": domain,
            "parsed": {k: v for k, v in parsed.items()},
            "raw": output,
        })
    except subprocess.TimeoutExpired:
        return jsonify({"ok": False, "domain": domain, "error": "WHOIS lookup timed out."}), 200
    except FileNotFoundError:
        return jsonify({"ok": False, "domain": domain, "error": "whois command not found on server."}), 200
    except Exception as e:
        return jsonify({"ok": False, "domain": domain, "error": str(e)}), 200


@bp.get("/api/portscan")
@login_required
def api_portscan():
    raw = (request.args.get("host") or "").strip()
    host = normalize_domain(raw)
    if not host:
        return jsonify({"ok": False, "error": "Please enter a valid host."}), 400

    # Comprehensive port → service label mapping
    KNOWN_PORTS = {
        1: "TCPMUX", 5: "RJE", 7: "Echo", 9: "Discard", 11: "SYSTAT",
        13: "Daytime", 17: "QOTD", 18: "MSP", 19: "CHARGEN", 20: "FTP-Data",
        21: "FTP", 22: "SSH", 23: "Telnet", 25: "SMTP", 37: "Time",
        42: "WINS", 43: "WHOIS", 49: "TACACS", 53: "DNS", 67: "DHCP-Server",
        68: "DHCP-Client", 69: "TFTP", 70: "Gopher", 79: "Finger", 80: "HTTP",
        81: "HTTP-Alt", 82: "HTTP-Alt", 83: "HTTP-Alt", 84: "HTTP-Alt",
        88: "Kerberos", 102: "ISO-TSAP", 104: "DICOM", 110: "POP3",
        111: "RPCBind", 113: "Ident", 119: "NNTP", 123: "NTP", 135: "MS-RPC",
        137: "NetBIOS-NS", 138: "NetBIOS-DGM", 139: "NetBIOS-SSN",
        143: "IMAP", 161: "SNMP", 162: "SNMP-Trap", 170: "Print-Srv",
        175: "VMNET", 179: "BGP", 194: "IRC", 199: "SMUX",
        201: "AppleTalk", 209: "QMTP", 210: "Z39.50", 213: "IPX",
        220: "IMAP3", 264: "BGMP", 318: "TSP", 323: "IMMP",
        383: "HP-Alarm", 389: "LDAP", 411: "Direct Connect",
        412: "Direct Connect", 427: "SLP", 443: "HTTPS", 444: "SNPP",
        445: "SMB", 464: "Kerberos-Pwd", 465: "SMTPS", 475: "Cybercash",
        491: "GO-Login", 497: "Retrospect", 500: "IKE/ISAKMP",
        502: "Modbus", 504: "Citadel", 510: "FCP", 512: "rexec",
        513: "rlogin", 514: "Syslog/RSH", 515: "LPD", 520: "RIP",
        521: "RIPng", 530: "RPC", 531: "AOL-IM", 532: "netnews",
        540: "UUCP", 543: "Klogin", 544: "Kshell", 546: "DHCPv6-Client",
        547: "DHCPv6-Server", 548: "AFP", 554: "RTSP", 556: "RFS",
        563: "NNTPS", 587: "Submission", 591: "FileMaker",
        593: "MS-DCOM", 601: "Syslog-TLS", 604: "TUNNEL",
        631: "IPP/CUPS", 636: "LDAPS", 639: "MSDP", 646: "LDP",
        647: "DHCP-Failover", 648: "RRP", 651: "IEEE-MMS",
        653: "SupportSoft", 654: "MMS/MMP", 657: "RMC",
        660: "macOS-Server", 666: "Doom", 674: "ACAP",
        688: "REALM-RUSD", 690: "VATP", 691: "MS-Exchange",
        694: "Linux-HA", 695: "IEEE-MMS-SSL", 698: "OLSR",
        700: "EPP", 701: "LMP", 702: "IRIS-BEEP",
        706: "SILC", 711: "TDP", 712: "TBRPF",
        720: "SMQP", 749: "Kerberos-Admin", 750: "Kerberos-v4",
        751: "Kerberos-Master", 752: "Kerberos-Passwd",
        753: "Kerberos-UseReg", 754: "Kerberos-IV",
        760: "Kerberos-Reg", 782: "Conserver", 783: "SpamAssassin",
        800: "mdbs-daemon", 808: "MS-Net", 829: "CMP",
        843: "Flash-Policy", 860: "iSCSI", 873: "Rsync",
        888: "CDDB", 901: "SWAT/VMware", 902: "VMware-Auth",
        903: "VMware-Remote", 953: "RNDC", 981: "SofaWare",
        989: "FTPS-Data", 990: "FTPS", 991: "NAS", 992: "TelnetS",
        993: "IMAPS", 994: "IRCS", 995: "POP3S", 999: "Applix",
        1000: "CADLOCK", 1001: "Webpush", 1010: "Surf",
        1023: "Reserved", 1024: "Reserved", 1025: "NFS/IIS",
        1026: "LSA/nterm", 1027: "IIS", 1028: "LPQ", 1029: "MS-LSAP",
        1080: "SOCKS", 1081: "PVUNIWIEN", 1099: "Java-RMI",
        1100: "MCTP", 1110: "EasyBits", 1119: "Battle.net",
        1167: "Phone", 1194: "OpenVPN", 1214: "Kazaa",
        1220: "QT-Server", 1234: "VLC-Stream", 1241: "Nessus",
        1270: "MS-OpMgr", 1311: "Dell-OpenManage", 1313: "BMC-PatrolDB",
        1314: "Photoscript", 1337: "WASTE", 1344: "ICAP",
        1352: "Lotus-Notes", 1433: "MS-SQL", 1434: "MS-SQL-Monitor",
        1443: "IES-LM", 1494: "Citrix-ICA", 1500: "VP-Admin",
        1501: "SKKSERV", 1503: "NetMeeting", 1512: "WINS",
        1521: "Oracle-DB", 1524: "Ingreslock", 1526: "Oracle-PDAP",
        1533: "Sametime", 1556: "Veritas-PBX", 1580: "tn-tl-r1",
        1583: "simbaexpress", 1588: "triquest-lm", 1594: "sixtrak",
        1600: "issd", 1641: "InvisionFTP", 1645: "RADIUS-Old",
        1646: "RADIUS-Acct-Old", 1649: "Kermit", 1666: "Perforce",
        1688: "NSJTP-Data", 1700: "MPS-Raft", 1701: "L2TP",
        1716: "xmsg", 1717: "fj-hdnet", 1718: "H.323-GK",
        1719: "H.323-GK-Disc", 1720: "H.323", 1723: "PPTP",
        1741: "CiscoWorks", 1755: "MMS/WMS", 1761: "cft-0",
        1782: "HP-hcip", 1783: "Decomp", 1801: "MSMQ",
        1812: "RADIUS", 1813: "RADIUS-Acct", 1863: "MSN-Messenger",
        1880: "Node-RED", 1883: "MQTT", 1900: "SSDP/UPnP",
        1935: "RTMP", 1947: "SentinelSRM", 1967: "Cisco-HSRP",
        1985: "Cisco-HSRP", 1998: "Cisco-X25", 1999: "Cisco-ID",
        2000: "Cisco-SCCP", 2001: "DC", 2002: "Globe",
        2003: "Finger/Carbon", 2004: "Mailbox", 2005: "deslogin",
        2006: "invokator", 2007: "dectalk", 2008: "conf",
        2009: "news", 2010: "search", 2013: "raid-am",
        2020: "xinupageserver", 2021: "servexec", 2022: "down",
        2030: "device2", 2033: "glogger", 2034: "scoremgr",
        2035: "imsldoc", 2038: "objectmanager", 2040: "lam",
        2041: "interbase", 2042: "isis", 2043: "isis-bcast",
        2045: "cdfunc", 2046: "sdfunc", 2047: "dls",
        2048: "dls-monitor", 2049: "NFS", 2065: "DLSw-Monitor",
        2068: "Advocate", 2080: "Autodesk-NLM", 2083: "cPanel-SSL",
        2086: "WHM", 2087: "WHM-SSL", 2095: "cPanel-Webmail",
        2096: "cPanel-Webmail-SSL", 2100: "amiganetfs",
        2105: "MiniPay", 2106: "MZAP", 2107: "BinTec-Admin",
        2108: "Comcam", 2111: "DSATP", 2119: "GSIGATEKEEPER",
        2121: "FTP-Proxy", 2126: "PktCable-Cops", 2135: "Grid-Engine",
        2144: "LiveLAN", 2160: "APC-Agent", 2161: "APC-Agent-SSL",
        2170: "EyeTV", 2179: "VMRdp", 2181: "ZooKeeper",
        2190: "TiVoConnect", 2196: "unknown", 2200: "ICI",
        2222: "DirectAdmin/SSH-Alt", 2251: "DIF-Port",
        2260: "Avent-Port", 2288: "NETML", 2301: "Compaq-HTTP",
        2302: "Halo", 2323: "3d-nfsd", 2366: "qip-login",
        2375: "Docker", 2376: "Docker-TLS", 2379: "etcd-Client",
        2380: "etcd-Peer", 2381: "Compaq-HTTPS",
        2399: "FileMaker-Data", 2401: "CVS", 2433: "Codasoft-Tag",
        2456: "Valheim", 2500: "RTA-Srv", 2522: "WinDB",
        2525: "SMTP-Alt", 2557: "NICETEC-Admin", 2601: "Zebra",
        2602: "Ripd", 2603: "Ospfd", 2604: "Bgpd",
        2605: "Bgpd", 2607: "Dell-Connection", 2608: "Wag-Service",
        2638: "Sybase-Anywhere", 2701: "SMS-RCINFO",
        2702: "SMS-XFER", 2710: "SSO-Service", 2717: "PN-RequesterS",
        2718: "PN-Requester2", 2725: "MSOLAP-PTP2",
        2800: "ACC-RAID", 2809: "Corba-LOC", 2811: "GSI-FTP",
        2869: "ICSLAP/UPnP", 2947: "GPSd", 2967: "Symantec-AV",
        3000: "Grafana/Node", 3001: "Nessus", 3003: "CGMS",
        3005: "Desktop-Vino", 3006: "Desktop-Vino-SSL",
        3025: "Arepa-Raft", 3030: "Arepa-Cas", 3031: "Apple-Remote",
        3050: "Firebird-DB", 3052: "APC-PowerChute",
        3057: "GoAhead-SSL", 3064: "RPrt", 3077: "Orbix-2000",
        3100: "OpCon", 3128: "Squid-Proxy", 3168: "PowerONNET",
        3211: "Avsecuremgmt", 3221: "XML-NM", 3260: "iSCSI-Target",
        3268: "MS-GC", 3269: "MS-GC-SSL", 3283: "Apple-Remote-Desktop",
        3300: "SAP-Gateway", 3301: "SAP-Dispatcher",
        3306: "MySQL", 3307: "MySQL-Alt", 3310: "ClamAV",
        3311: "MCNS-Tel-Ret", 3312: "Appman-Server",
        3333: "DEC-Notes", 3351: "Pervasive-SQL",
        3367: "Satvision-Data", 3369: "SatVision-Data-SSL",
        3372: "TIP2", 3389: "RDP", 3390: "DIS-C",
        3404: "Removed", 3476: "nppmp", 3493: "NUT",
        3516: "Smartcard-Port", 3527: "Microsoft-MQS",
        3535: "MS-LA", 3546: "unknown", 3551: "Apcupsd",
        3580: "nati-svrloc", 3659: "Apple-SASL",
        3689: "iTunes-DAAP", 3690: "SVN", 3702: "WS-Discovery",
        3749: "CimTrak", 3784: "BFD-Control", 3785: "BFD-Echo",
        3799: "RADIUS-Dyn-Auth", 3800: "pwgpsi",
        3801: "ibm-mgr", 3827: "netmpi", 3828: "neteh",
        3851: "SpectraPort", 3869: "OVSAM-d-Agent",
        3871: "Avocent-ACS", 3878: "fotogcad",
        3880: "IGRS", 3889: "dandv-tester",
        3905: "mupdate", 3914: "listcrt-port-2",
        3918: "pktcablemmcops", 3920: "exasoftport1",
        3945: "emcads", 3971: "lanrevserver",
        3978: "Minecraft-RCON", 3979: "OpenTTD",
        3986: "MAPPER-WS-Eth", 3995: "AES-Discovery",
        3998: "DNX", 4000: "Diablo-II", 4001: "NewOak",
        4002: "pxc-spvr-ct", 4003: "pxc-splr-ft",
        4004: "pxc-roid", 4005: "pxc-pin", 4006: "pxc-spvr",
        4022: "Dnox", 4040: "Spark-UI", 4045: "lockd",
        4050: "unknown", 4063: "ice-router", 4064: "ice-srouter",
        4070: "Spotify", 4089: "OpenCORE",
        4090: "omasgport", 4093: "PVXPlus",
        4096: "BRE", 4100: "IGo-Incognito",
        4111: "Xgrid", 4116: "smartcard-tls",
        4125: "RWW", 4190: "ManageSieve",
        4200: "Angular-Dev", 4224: "Xtell",
        4226: "unknown", 4242: "Quassel", 4243: "Docker-Alt",
        4321: "RWHOIS", 4343: "UNICALL", 4369: "EPMD",
        4443: "HTTPS-Alt", 4444: "KRB524/NV-Video",
        4445: "UPNOTIFYP", 4500: "IPSec-NAT-T",
        4502: "Silverlight", 4505: "SaltStack-Pub",
        4506: "SaltStack-Ret", 4534: "Armagetron",
        4567: "Sinatra", 4569: "IAX2", 4590: "RID",
        4662: "eDonkey", 4711: "eMule-Web", 4712: "Condor-Admin",
        4730: "Gearman", 4840: "OPC-UA", 4843: "OPC-UA-TLS",
        4848: "GlassFish-Admin", 4899: "Radmin",
        4900: "HP-WBEM", 4949: "Munin", 4993: "HomeKit",
        5000: "UPnP/Flask", 5001: "Synology/iperf",
        5002: "RFE", 5003: "FileMaker", 5004: "RTP",
        5005: "RTP", 5006: "wsm-server", 5007: "wsm-server-ssl",
        5009: "Apple-Airport", 5010: "Telelpathstart",
        5025: "SCPI-Raw", 5050: "Yahoo-Messenger",
        5051: "ITA-Agent", 5060: "SIP", 5061: "SIP-TLS",
        5080: "OnScreen", 5090: "unknown",
        5093: "Sentinel-LM", 5094: "Hart-IP",
        5100: "admd", 5104: "unknown",
        5108: "VPNM", 5150: "unknown",
        5190: "AIM/ICQ", 5222: "XMPP-Client",
        5223: "XMPP-Client-SSL", 5228: "Google-Play",
        5269: "XMPP-Server", 5280: "XMPP-BOSH",
        5298: "Presence", 5353: "mDNS",
        5357: "WSDAPI", 5400: "VNC-HTTP",
        5405: "NetSupport", 5432: "PostgreSQL",
        5433: "PostgreSQL-Alt", 5440: "unknown",
        5443: "Pearson-SSL", 5445: "SMiLES",
        5500: "VNC-HTTP-Alt", 5510: "secureidprop",
        5544: "unknown", 5550: "sdadmind",
        5555: "ADB/FreeCiv", 5556: "FreeNAS",
        5560: "iSCSI-Storage", 5601: "Kibana",
        5631: "pcANYWHERE-Data", 5632: "pcANYWHERE-Stat",
        5666: "NRPE", 5672: "AMQP", 5673: "JXTA",
        5683: "CoAP", 5800: "VNC-HTTP", 5801: "VNC-HTTP-1",
        5900: "VNC", 5901: "VNC-1", 5902: "VNC-2",
        5903: "VNC-3", 5938: "TeamViewer",
        5984: "CouchDB", 5985: "WinRM-HTTP",
        5986: "WinRM-HTTPS", 5999: "CVSup",
        6000: "X11", 6001: "X11-1", 6002: "X11-2",
        6003: "X11-3", 6004: "X11-4", 6005: "X11-5",
        6006: "X11-6", 6007: "X11-7", 6008: "X11-8",
        6009: "X11-9", 6050: "Arcserve",
        6060: "X11-Alt", 6100: "Vino-Mirror",
        6112: "Battle.net", 6129: "DameWare",
        6200: "LM-X", 6201: "thermo-calc",
        6225: "unknown", 6227: "unknown",
        6300: "BMC-GRX", 6346: "Gnutella",
        6347: "Gnutella-Alt", 6379: "Redis",
        6389: "CLARiiON", 6432: "PgBouncer",
        6443: "Kubernetes-API", 6444: "SGI-Grid",
        6502: "Netop-Biz", 6543: "Pyramid",
        6565: "unknown", 6566: "SANE",
        6567: "eSilo-SCP", 6580: "Parsec-Master",
        6588: "AnalogX-Proxy", 6600: "MPD",
        6646: "unknown", 6660: "IRC-Alt",
        6661: "IRC-Alt", 6662: "IRC-Alt",
        6663: "IRC-Alt", 6664: "IRC-Alt",
        6665: "IRC-Alt", 6666: "IRC-Alt",
        6667: "IRC", 6668: "IRC-Alt",
        6669: "IRC-Alt", 6679: "Osaut-IRCS",
        6697: "IRC-TLS", 6699: "Napster",
        6789: "IBM-DB2-Admin", 6881: "BitTorrent",
        6888: "MUSE", 6969: "acmsoda",
        7000: "AFS3-Fileserver", 7001: "WebLogic",
        7002: "WebLogic-SSL", 7004: "AFS3-KAuth",
        7005: "AFS3-VolSer", 7006: "AFS3-Errors",
        7007: "AFS3-BOS", 7008: "AFS3-Update",
        7009: "AFS3-Rmtsys", 7010: "Virusscan",
        7025: "Zimbra-LMTP", 7047: "unknown",
        7070: "RealServer", 7071: "Zimbra-Admin",
        7080: "Emprise", 7100: "X-Font-Server",
        7171: "Tibia", 7200: "FODMS",
        7201: "DLIP", 7210: "MaxDB",
        7272: "WatchMe", 7396: "Thinlinc-Web",
        7400: "RTPS-Discovery", 7401: "RTPS-DD-UT",
        7402: "RTPS-DD-MT", 7443: "Oracle-AS-HTTPS",
        7474: "Neo4j-HTTP", 7473: "Neo4j-HTTPS",
        7547: "CWMP", 7548: "Tideway-D-S",
        7574: "Solr", 7634: "hddtemp",
        7657: "I2P-HTTP", 7676: "IMQBROKERD",
        7777: "iChat", 7778: "Interwise",
        7779: "Vstat", 7800: "ASR",
        7878: "Radarr", 7979: "Micromuse",
        8000: "HTTP-Alt", 8001: "HTTP-Alt",
        8002: "Teradici", 8003: "MCTP",
        8006: "Proxmox", 8008: "HTTP-Alt",
        8009: "AJP13", 8010: "XMPP-BOSH",
        8020: "HDFS-NameNode", 8025: "MailHog",
        8030: "YARN-RM", 8042: "YARN-NM",
        8060: "Roku", 8069: "Odoo",
        8080: "HTTP-Proxy", 8081: "HTTP-Alt",
        8082: "HTTP-Alt", 8083: "HTTP-Alt",
        8084: "HTTP-Alt", 8085: "HTTP-Alt",
        8086: "InfluxDB", 8087: "Riak-PB",
        8088: "Riak-HTTP/YARN", 8089: "Splunk-Mgmt",
        8090: "Confluence", 8091: "Couchbase-Web",
        8096: "Jellyfin", 8098: "unknown",
        8099: "unknown", 8100: "Xprint",
        8111: "TeamCity", 8112: "Deluge-Web",
        8118: "Privoxy", 8123: "Home-Assistant",
        8126: "StatsD", 8139: "Puppet",
        8140: "Puppet-Master", 8161: "ActiveMQ-Web",
        8172: "MS-Deploy", 8180: "HTTP-Alt",
        8181: "HTTP-Alt", 8200: "GoAnywhere",
        8222: "VMware-Server", 8243: "HTTPS-Alt",
        8280: "HTTP-Alt", 8281: "HTTP-Alt",
        8291: "MikroTik-Winbox", 8300: "Consul-Server",
        8301: "Consul-LAN", 8302: "Consul-WAN",
        8333: "Bitcoin", 8334: "Bitcoin-JSON",
        8383: "HTTP-Alt", 8384: "Syncthing-GUI",
        8388: "Shadowsocks", 8400: "CVP",
        8443: "HTTPS-Alt", 8444: "unknown",
        8480: "unknown", 8500: "Consul-HTTP",
        8530: "WSUS-HTTP", 8531: "WSUS-HTTPS",
        8545: "Ethereum-JSON-RPC", 8554: "RTSP-Alt",
        8600: "Consul-DNS", 8649: "Ganglia",
        8686: "Sun-AppSrv", 8688: "OpenRemote",
        8765: "Ultraseek", 8767: "TeamSpeak",
        8834: "Nessus-XMLRPC", 8880: "CDDBP-Alt",
        8883: "MQTT-TLS", 8888: "HTTP-Alt",
        8889: "Desktop-Sharing", 8983: "Apache-Solr",
        9000: "SonarQube/PHP-FPM", 9001: "Tor-ORPort",
        9002: "unknown", 9003: "PHP-Xdebug",
        9009: "Pichat", 9010: "Secure-Web",
        9011: "unknown", 9042: "Cassandra-CQL",
        9043: "WebSphere-Admin", 9050: "Tor-SOCKS",
        9051: "Tor-Control", 9060: "WebSphere-Admin-HTTP",
        9080: "GlassFish-HTTP", 9081: "Cisco-AQOS",
        9090: "Prometheus/Cockpit", 9091: "Transmission-Web",
        9092: "Kafka", 9093: "Kafka-TLS",
        9100: "JetDirect", 9101: "Bacula-Dir",
        9102: "Bacula-FD", 9103: "Bacula-SD",
        9110: "SSMP", 9111: "DragonIDSConsole",
        9160: "Cassandra-Thrift", 9191: "Sun-AppSrv-Admin",
        9200: "Elasticsearch", 9201: "Elasticsearch",
        9300: "Elasticsearch-Transport", 9306: "Sphinx-SphinxQL",
        9312: "Sphinx-SphinxAPI", 9389: "AD-Web-Services",
        9418: "Git", 9443: "Tungsten-HTTPS",
        9500: "ISPConfig", 9530: "unknown",
        9595: "PRESTOchango", 9600: "Logstash",
        9666: "unknown", 9876: "SD",
        9898: "MonkeyCom", 9899: "SCTP-Tunneling",
        9900: "IUA", 9943: "unknown",
        9944: "unknown", 9981: "TVHeadend",
        9998: "Distinct32", 9999: "Urchin",
        10000: "Webmin/NDMP", 10001: "SCP-Config",
        10010: "RxAPI", 10050: "Zabbix-Agent",
        10051: "Zabbix-Server", 10080: "Amanda",
        10110: "NMEA-0183", 10243: "MS-WSUS",
        10250: "Kubelet", 10255: "Kubelet-RO",
        10443: "unknown", 10554: "unknown",
        10616: "unknown", 10621: "unknown",
        10626: "unknown", 10628: "unknown",
        10629: "unknown", 11000: "unknown",
        11001: "unknown", 11211: "Memcached",
        11235: "unknown", 11311: "ROS-Master",
        12000: "CouchDB-Cluster", 12345: "NetBus",
        12443: "unknown", 13000: "unknown",
        13720: "NetBackup", 13721: "NetBackup",
        13722: "NetBackup", 13724: "Veritas-VxSS",
        13782: "NetBackup-BPCD", 13783: "NetBackup-VOPIED",
        14000: "unknown", 14147: "unknown",
        14265: "IOTA", 14443: "unknown",
        15000: "Hydap", 15672: "RabbitMQ-Mgmt",
        16000: "Oracle-MTS", 16010: "HBase-Master",
        16020: "HBase-Region", 16080: "Mac-Sharing",
        17000: "unknown", 17500: "Dropbox-LAN",
        18080: "HTTP-Alt", 18081: "HTTP-Alt",
        18091: "Couchbase-Web-SSL", 18092: "Couchbase-CAPI-SSL",
        19132: "Minecraft-Bedrock", 19150: "Gkrellm",
        19226: "AdminSecure", 19999: "Netdata",
        20000: "DNP3", 20547: "unknown",
        20880: "Dubbo", 21025: "Starbound",
        22000: "Syncthing", 22222: "unknown",
        23023: "unknown", 24800: "Synergy",
        25000: "unknown", 25565: "Minecraft",
        25575: "Minecraft-RCON", 26000: "Quake",
        27015: "Steam-SRCDS", 27017: "MongoDB",
        27018: "MongoDB-Shard", 27019: "MongoDB-Config",
        28015: "Rust-Game", 28017: "MongoDB-HTTP",
        29418: "Gerrit-SSH", 30000: "unknown",
        30303: "Ethereum-P2P", 32400: "Plex",
        32768: "Filenet-TMS", 33060: "MySQL-X",
        33848: "Jenkins-Agent", 35357: "Keystone-Admin",
        37777: "Dahua-DVR", 40000: "SafeNet",
        43594: "RuneScape", 44818: "EtherNet/IP",
        47001: "WinRM", 49151: "Reserved",
        49152: "Dynamic", 50000: "SAP-Router",
        50070: "HDFS-Web", 51413: "Transmission-BT",
        54321: "unknown", 55555: "unknown",
        60000: "unknown", 61613: "STOMP", 61616: "ActiveMQ",
        62078: "iPhone-Sync", 64738: "Mumble",
    }

    common_scan_ports = {
        21: "FTP", 22: "SSH", 25: "SMTP", 53: "DNS", 80: "HTTP",
        110: "POP3", 143: "IMAP", 443: "HTTPS", 465: "SMTPS",
        587: "Submission", 993: "IMAPS", 995: "POP3S",
        3306: "MySQL", 5432: "PostgreSQL", 8080: "HTTP-Proxy", 8443: "HTTPS-Alt",
    }

    scan_mode = (request.args.get("mode") or "common").strip().lower()

    try:
        resolved_ip = socket.gethostbyname(host)
    except socket.gaierror:
        return jsonify({"ok": False, "host": host, "error": f"Cannot resolve {host}."}), 200

    results: list[dict] = []

    if scan_mode == "all":
        timeout_s = 0.5
        max_workers = 200

        def scan_port(port: int) -> dict | None:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(timeout_s)
                result = s.connect_ex((resolved_ip, port))
                s.close()
                if result == 0:
                    label = KNOWN_PORTS.get(port, "")
                    return {"port": port, "service": label, "open": True}
            except Exception:
                pass
            return None

        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = {pool.submit(scan_port, p): p for p in range(1, 65536)}
            for f in as_completed(futures):
                r = f.result()
                if r is not None:
                    results.append(r)
    else:
        timeout_s = 1.5

        def scan_port_common(port: int, label: str) -> dict:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(timeout_s)
                result = s.connect_ex((resolved_ip, port))
                s.close()
                return {"port": port, "service": label, "open": result == 0}
            except Exception:
                return {"port": port, "service": label, "open": False}

        with ThreadPoolExecutor(max_workers=16) as pool:
            futures = {pool.submit(scan_port_common, p, lbl): p for p, lbl in common_scan_ports.items()}
            for f in as_completed(futures):
                results.append(f.result())

    results.sort(key=lambda r: r["port"])
    return jsonify({
        "ok": True,
        "host": host,
        "ip": resolved_ip,
        "mode": scan_mode,
        "ports": results,
        "open_count": sum(1 for r in results if r["open"]),
    })


@bp.get("/api/dnsprop")
@login_required
def api_dns_propagation():
    if dns is None:
        return jsonify({"ok": False, "error": "dnspython is not installed."}), 400

    raw = (request.args.get("domain") or "").strip()
    qtype = (request.args.get("type") or "A").strip().upper()
    if qtype not in ("A", "AAAA", "MX", "NS", "TXT", "CNAME"):
        qtype = "A"
    domain = normalize_domain(raw)
    if not is_valid_domain(domain):
        return jsonify({"ok": False, "error": "Please enter a valid domain."}), 400

    resolvers_map = {
        "Google": "8.8.8.8",
        "Google 2": "8.8.4.4",
        "Cloudflare": "1.1.1.1",
        "Cloudflare 2": "1.0.0.1",
        "Quad9": "9.9.9.9",
        "OpenDNS": "208.67.222.222",
        "OpenDNS 2": "208.67.220.220",
        "Comodo": "8.26.56.26",
        "Level3": "4.2.2.1",
        "Verisign": "64.6.64.6",
    }

    def query_resolver(name: str, ip: str) -> dict:
        r = dns.resolver.Resolver(configure=False)
        r.nameservers = [ip]
        r.timeout = 3.0
        r.lifetime = 5.0
        t0 = time.perf_counter()
        try:
            res = r.resolve(domain, qtype)
            ms = int((time.perf_counter() - t0) * 1000)
            answers = sorted({str(rr).strip().rstrip(".") for rr in res})
            ttl = getattr(getattr(res, "rrset", None), "ttl", None)
            return {"resolver": name, "ip": ip, "answers": answers, "ttl": ttl, "ms": ms, "error": None}
        except Exception as e:
            ms = int((time.perf_counter() - t0) * 1000)
            return {"resolver": name, "ip": ip, "answers": [], "ttl": None, "ms": ms, "error": str(e)}

    results: list[dict] = []
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = {pool.submit(query_resolver, n, ip): n for n, ip in resolvers_map.items()}
        for f in as_completed(futures):
            results.append(f.result())

    results.sort(key=lambda r: r["resolver"])
    consistent = len({tuple(r["answers"]) for r in results if r["answers"]}) <= 1
    return jsonify({
        "ok": True,
        "domain": domain,
        "type": qtype,
        "results": results,
        "consistent": consistent,
    })


@bp.get("/api/mtr")
@login_required
def api_mtr():
    raw = (request.args.get("host") or "").strip()
    host = normalize_domain(raw)
    if not host:
        return jsonify({"ok": False, "error": "Please enter a valid host."}), 400
    count = min(int(request.args.get("count") or 5), 10)

    def generate():
        try:
            proc = subprocess.Popen(
                ["mtr", "--report-wide", "--no-dns", "-c", str(count), host],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, bufsize=1,
            )
            for line in iter(proc.stdout.readline, ""):
                stripped = line.rstrip("\n")
                if stripped:
                    yield f"data: {json.dumps({'type': 'line', 'text': stripped})}\n\n"
            proc.wait(timeout=60)
            yield f"data: {json.dumps({'type': 'done', 'exit_code': proc.returncode})}\n\n"
        except FileNotFoundError:
            yield f"data: {json.dumps({'type': 'error', 'text': 'mtr command not found on server.'})}\n\n"
        except Exception as e:
            yield f"data: {json.dumps({'type': 'error', 'text': str(e)})}\n\n"

    return Response(generate(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@bp.get("/api/smtptest")
@login_required
def api_smtp_test():
    raw = (request.args.get("host") or "").strip()
    host = normalize_domain(raw)
    if not host:
        return jsonify({"ok": False, "error": "Please enter a valid host."}), 400
    port = int(request.args.get("port") or 587)
    if port not in (25, 465, 587):
        port = 587

    checks: list[dict] = []
    banner = None
    ehlo_features: list[str] = []
    starttls_ok = False
    tls_info: dict | None = None
    hint: str | None = None

    # Quick TCP reachability pre-check (3s timeout)
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(3)
        s.connect((host, port))
        s.close()
    except socket.timeout:
        checks.append({"test": "TCP Connect", "ok": False,
                        "detail": f"Port {port} timed out (3s). Port may be blocked by firewall."})
        if port == 25:
            hint = "Port 25 is often blocked by hosting providers. Try port 587 (submission) or 465 (SMTPS)."
            # Probe 587 and 465 to suggest alternatives
            alt_open: list[int] = []
            for alt in (587, 465):
                try:
                    s2 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    s2.settimeout(3)
                    s2.connect((host, alt))
                    s2.close()
                    alt_open.append(alt)
                except Exception:
                    pass
            if alt_open:
                hint += f" Ports reachable: {', '.join(str(p) for p in alt_open)}."
        return jsonify({
            "ok": True, "host": host, "port": port, "banner": None,
            "ehlo_features": [], "starttls": False, "tls_info": None,
            "checks": checks, "hint": hint,
        })
    except ConnectionRefusedError:
        checks.append({"test": "TCP Connect", "ok": False,
                        "detail": f"Connection refused on port {port}."})
        return jsonify({
            "ok": True, "host": host, "port": port, "banner": None,
            "ehlo_features": [], "starttls": False, "tls_info": None,
            "checks": checks, "hint": None,
        })
    except Exception as e:
        checks.append({"test": "TCP Connect", "ok": False, "detail": str(e)})
        return jsonify({
            "ok": True, "host": host, "port": port, "banner": None,
            "ehlo_features": [], "starttls": False, "tls_info": None,
            "checks": checks, "hint": None,
        })

    try:
        t0 = time.perf_counter()
        if port == 465:
            srv = smtplib.SMTP_SSL(host, port, timeout=10)
        else:
            srv = smtplib.SMTP(host, port, timeout=10)
        ms = int((time.perf_counter() - t0) * 1000)
        banner = srv.getwelcome().decode("utf-8", errors="replace") if srv.getwelcome() else None
        checks.append({"test": "Connect", "ok": True, "detail": f"Connected in {ms}ms on port {port}"})

        code, msg = srv.ehlo("domaincheck.local")
        ehlo_ok = 200 <= code < 300
        ehlo_resp = msg.decode("utf-8", errors="replace") if isinstance(msg, bytes) else str(msg)
        ehlo_features = [l.strip() for l in ehlo_resp.splitlines() if l.strip()]
        checks.append({"test": "EHLO", "ok": ehlo_ok, "detail": f"Code {code}"})

        if port != 465:
            try:
                code_tls, msg_tls = srv.starttls()
                starttls_ok = 200 <= code_tls < 300
                checks.append({"test": "STARTTLS", "ok": starttls_ok, "detail": f"Code {code_tls}"})
                if starttls_ok:
                    sock = srv.sock
                    if hasattr(sock, "version"):
                        tls_info = {"version": sock.version(), "cipher": str(sock.cipher())}
                    srv.ehlo("domaincheck.local")
            except smtplib.SMTPNotSupportedError:
                checks.append({"test": "STARTTLS", "ok": False, "detail": "Not supported"})
            except Exception as e:
                checks.append({"test": "STARTTLS", "ok": False, "detail": str(e)})
        else:
            starttls_ok = True
            checks.append({"test": "TLS (implicit)", "ok": True, "detail": "Port 465 uses implicit TLS"})
            sock = srv.sock
            if hasattr(sock, "version"):
                tls_info = {"version": sock.version(), "cipher": str(sock.cipher())}

        has_auth = any("auth" in f.lower() for f in ehlo_features)
        checks.append({"test": "AUTH advertised", "ok": has_auth, "detail": "Yes" if has_auth else "No"})

        srv.quit()
    except smtplib.SMTPConnectError as e:
        checks.append({"test": "Connect", "ok": False, "detail": str(e)})
    except socket.timeout:
        checks.append({"test": "Connect", "ok": False, "detail": "Connection timed out during SMTP handshake"})
    except ConnectionRefusedError:
        checks.append({"test": "Connect", "ok": False, "detail": "Connection refused"})
    except Exception as e:
        checks.append({"test": "Error", "ok": False, "detail": str(e)})

    return jsonify({
        "ok": True,
        "host": host,
        "port": port,
        "banner": banner,
        "ehlo_features": ehlo_features,
        "starttls": starttls_ok,
        "tls_info": tls_info,
        "checks": checks,
        "hint": hint,
    })


@bp.get("/api/spfdkimdmarc")
@login_required
def api_spf_dkim_dmarc():
    if dns is None:
        return jsonify({"ok": False, "error": "dnspython is not installed."}), 400

    raw = (request.args.get("domain") or "").strip()
    domain = normalize_domain(raw)
    if not is_valid_domain(domain):
        return jsonify({"ok": False, "error": "Please enter a valid domain."}), 400

    resolver = dns.resolver.Resolver(configure=True)
    resolver.timeout = 3.0
    resolver.lifetime = 5.0

    results: dict = {}

    # SPF
    spf_records: list[str] = []
    spf_valid = False
    spf_errors: list[str] = []
    try:
        txt_res = resolver.resolve(domain, "TXT")
        for rdata in txt_res:
            txt_val = "".join(
                s.decode("utf-8", errors="replace") if isinstance(s, bytes) else str(s)
                for s in getattr(rdata, "strings", [])
            ).strip()
            if txt_val.lower().startswith("v=spf1"):
                spf_records.append(txt_val)
    except Exception as e:
        spf_errors.append(str(e))

    if not spf_records:
        spf_errors.append("No SPF record found.")
    elif len(spf_records) > 1:
        spf_errors.append(f"Multiple SPF records found ({len(spf_records)}). Only one is allowed.")
    else:
        spf_valid = True
        rec = spf_records[0]
        lookups = len(_re.findall(r'\b(include:|a:|mx:|ptr:|exists:)', rec, _re.IGNORECASE))
        if "redirect=" in rec:
            lookups += 1
        if lookups > 10:
            spf_errors.append(f"Too many DNS lookups ({lookups}). SPF allows max 10.")
            spf_valid = False
        if not rec.rstrip().endswith(("-all", "~all", "?all", "+all")):
            spf_errors.append("Missing terminal mechanism (-all, ~all, etc.).")

    results["spf"] = {
        "records": spf_records,
        "valid": spf_valid,
        "errors": spf_errors,
    }

    # DKIM (check common selectors)
    dkim_selectors = ["default", "google", "selector1", "selector2", "k1", "dkim", "mail", "s1", "s2"]
    dkim_found: list[dict] = []
    for sel in dkim_selectors:
        try:
            dkim_res = resolver.resolve(f"{sel}._domainkey.{domain}", "TXT")
            for rdata in dkim_res:
                txt_val = "".join(
                    s.decode("utf-8", errors="replace") if isinstance(s, bytes) else str(s)
                    for s in getattr(rdata, "strings", [])
                ).strip()
                if txt_val:
                    dkim_found.append({"selector": sel, "record": txt_val})
        except Exception:
            pass

    results["dkim"] = {
        "selectors_checked": dkim_selectors,
        "found": dkim_found,
        "valid": len(dkim_found) > 0,
    }

    # DMARC
    dmarc_record = None
    dmarc_valid = False
    dmarc_errors: list[str] = []
    dmarc_parsed: dict = {}
    try:
        dmarc_res = resolver.resolve(f"_dmarc.{domain}", "TXT")
        for rdata in dmarc_res:
            txt_val = "".join(
                s.decode("utf-8", errors="replace") if isinstance(s, bytes) else str(s)
                for s in getattr(rdata, "strings", [])
            ).strip()
            if txt_val.lower().startswith("v=dmarc1"):
                dmarc_record = txt_val
                break
    except Exception as e:
        dmarc_errors.append(str(e))

    if not dmarc_record:
        dmarc_errors.append("No DMARC record found.")
    else:
        dmarc_valid = True
        for part in dmarc_record.split(";"):
            part = part.strip()
            if "=" in part:
                k, _, v = part.partition("=")
                dmarc_parsed[k.strip().lower()] = v.strip()
        if dmarc_parsed.get("p", "").lower() == "none":
            dmarc_errors.append("Policy is 'none' — no enforcement.")

    results["dmarc"] = {
        "record": dmarc_record,
        "parsed": dmarc_parsed,
        "valid": dmarc_valid,
        "errors": dmarc_errors,
    }

    return jsonify({"ok": True, "domain": domain, "results": results})


@bp.get("/api/emaildelivery")
@login_required
def api_email_deliverability():
    if dns is None:
        return jsonify({"ok": False, "error": "dnspython is not installed."}), 400

    raw_email = (request.args.get("email") or "").strip()
    if "@" not in raw_email:
        return jsonify({"ok": False, "error": "Please enter a valid email address."}), 400

    local_part, _, email_domain = raw_email.partition("@")
    email_domain = email_domain.strip().lower()
    if not email_domain:
        return jsonify({"ok": False, "error": "Invalid email domain."}), 400

    resolver = dns.resolver.Resolver(configure=True)
    resolver.timeout = 3.0
    resolver.lifetime = 5.0

    checks: list[dict] = []

    # MX lookup
    mx_hosts: list[str] = []
    try:
        mx_res = resolver.resolve(email_domain, "MX")
        mx_hosts = sorted(
            [(getattr(r, "preference", 99), str(getattr(r, "exchange", r)).strip().rstrip(".")) for r in mx_res],
            key=lambda x: x[0],
        )
        mx_hosts_str = [f"{p} {h}" for p, h in mx_hosts]
        checks.append({"test": "MX Records", "ok": True, "detail": ", ".join(mx_hosts_str)})
    except Exception as e:
        checks.append({"test": "MX Records", "ok": False, "detail": str(e)})
        return jsonify({"ok": True, "email": raw_email, "checks": checks, "deliverable": None})

    if not mx_hosts:
        checks.append({"test": "MX Records", "ok": False, "detail": "No MX records found."})
        return jsonify({"ok": True, "email": raw_email, "checks": checks, "deliverable": None})

    # SMTP RCPT TO test against highest-priority MX
    target_mx = mx_hosts[0][1]
    deliverable = None
    try:
        srv = smtplib.SMTP(target_mx, 25, timeout=10)
        srv.ehlo("domaincheck.local")
        try:
            srv.starttls()
            srv.ehlo("domaincheck.local")
        except Exception:
            pass
        srv.mail("test@domaincheck.local")
        code, msg = srv.rcpt(raw_email)
        msg_str = msg.decode("utf-8", errors="replace") if isinstance(msg, bytes) else str(msg)
        if code == 250:
            deliverable = True
            checks.append({"test": "RCPT TO", "ok": True, "detail": f"Accepted ({code} {msg_str})"})
        elif code == 550:
            deliverable = False
            checks.append({"test": "RCPT TO", "ok": False, "detail": f"Rejected ({code} {msg_str})"})
        else:
            checks.append({"test": "RCPT TO", "ok": None, "detail": f"Code {code}: {msg_str}"})
        srv.quit()
    except smtplib.SMTPConnectError as e:
        checks.append({"test": "SMTP Connect", "ok": False, "detail": str(e)})
    except socket.timeout:
        checks.append({"test": "SMTP Connect", "ok": False, "detail": "Connection timed out"})
    except ConnectionRefusedError:
        checks.append({"test": "SMTP Connect", "ok": False, "detail": "Connection refused"})
    except Exception as e:
        checks.append({"test": "SMTP Test", "ok": False, "detail": str(e)})

    return jsonify({"ok": True, "email": raw_email, "checks": checks, "deliverable": deliverable})


@bp.get("/api/reversedns")
@login_required
def api_reversedns():
    raw = (request.args.get("ip") or "").strip()
    if not raw:
        return jsonify({"ok": False, "error": "Please enter an IP address."}), 400

    import ipaddress

    # Resolve hostname to IP if needed
    ip_str = raw
    resolved_from = None
    try:
        ipaddress.ip_address(raw)
    except ValueError:
        # It's a hostname, resolve it first
        try:
            ip_str = socket.gethostbyname(raw)
            resolved_from = raw
        except socket.gaierror:
            return jsonify({"ok": False, "error": f"Cannot resolve '{raw}'."}), 200

    results = []

    # Method 1: socket.gethostbyaddr (OS resolver)
    try:
        hostname, aliases, addrs = socket.gethostbyaddr(ip_str)
        if hostname:
            results.append({"hostname": hostname, "source": "PTR (OS resolver)", "aliases": aliases or []})
    except (socket.herror, socket.gaierror):
        pass

    # Method 2: dnspython PTR lookup
    if dns is not None:
        try:
            import dns.reversename as _dnsrev
            rev_name = _dnsrev.from_address(ip_str)
            answers = dns.resolver.resolve(rev_name, "PTR")
            for rdata in answers:
                ptr_val = str(rdata).rstrip(".")
                if not any(r["hostname"] == ptr_val for r in results):
                    results.append({"hostname": ptr_val, "source": "PTR (dnspython)", "aliases": []})
        except Exception:
            pass

    # Try to get additional forward-confirmed info
    for r in results:
        r["forward_confirmed"] = False
        try:
            fwd_ip = socket.gethostbyname(r["hostname"])
            r["forward_ip"] = fwd_ip
            r["forward_confirmed"] = (fwd_ip == ip_str)
        except Exception:
            r["forward_ip"] = None

    return jsonify({
        "ok": True,
        "ip": ip_str,
        "input": raw,
        "resolved_from": resolved_from,
        "results": results,
        "count": len(results),
    })


@bp.get("/api/geoip")
@login_required
def api_geoip():
    raw = (request.args.get("ip") or "").strip()
    if not raw:
        return jsonify({"ok": False, "error": "Please enter an IP address or domain."}), 400

    host = raw
    try:
        resolved_ip = socket.gethostbyname(host)
    except socket.gaierror:
        return jsonify({"ok": False, "error": f"Cannot resolve {host}."}), 200

    import urllib.request
    try:
        url = f"http://ip-api.com/json/{resolved_ip}?fields=status,message,country,regionName,city,zip,lat,lon,timezone,isp,org,as,query"
        req = urllib.request.Request(url)
        req.add_header("User-Agent", "DomainCheck/1.0")
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if data.get("status") == "fail":
            return jsonify({"ok": False, "error": data.get("message", "Lookup failed.")}), 200
        return jsonify({
            "ok": True,
            "ip": resolved_ip,
            "input": raw,
            "country": data.get("country"),
            "region": data.get("regionName"),
            "city": data.get("city"),
            "zip": data.get("zip"),
            "lat": data.get("lat"),
            "lon": data.get("lon"),
            "timezone": data.get("timezone"),
            "isp": data.get("isp"),
            "org": data.get("org"),
            "asn": data.get("as"),
        })
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 200


_PASSPHRASE_WORDS = [
    "abandon","ability","able","about","above","absent","absorb","abstract","absurd","abuse",
    "access","accident","account","accuse","achieve","acid","across","action","actor","actress",
    "actual","adapt","address","adjust","admit","adult","advance","advice","afford","afraid",
    "again","agent","agree","ahead","alarm","album","alert","alien","allow","almost","alone",
    "alpha","already","also","alter","always","amateur","amazing","among","amount","amused",
    "anchor","ancient","anger","angle","angry","animal","ankle","announce","annual","another",
    "answer","antenna","antique","anxiety","apart","apology","appear","apple","approve","april",
    "arch","arctic","arena","argue","armor","army","arrange","arrest","arrive","arrow","artist",
    "artwork","aspect","attack","attend","auction","audit","august","aunt","author","autumn",
    "average","avocado","avoid","awake","aware","awesome","awful","axis","baby","bachelor",
    "bacon","badge","balance","balcony","banana","banner","barely","bargain","barrel","basket",
    "battle","beach","beauty","become","before","begin","behave","behind","believe","below",
    "bench","benefit","best","betray","better","between","beyond","bicycle","bird","birth",
    "bitter","black","blade","blame","blanket","blast","bleak","bless","blind","blood","blossom",
    "blue","blur","blush","board","boat","body","bomb","bone","bonus","book","boost","border",
    "boring","borrow","boss","bottom","bounce","brain","brand","brave","bread","breeze","brick",
    "bridge","brief","bright","bring","brisk","broken","brother","brown","brush","bubble",
    "buddy","budget","buffalo","build","bullet","bundle","burden","burger","burst","business",
    "busy","butter","buyer","cabin","cable","cactus","cage","cake","call","calm","camera",
    "camp","canal","cancel","candy","capable","capital","captain","carbon","cargo","carpet",
    "carry","casino","castle","casual","catalog","catch","category","cattle","caught","cause",
    "caution","cave","ceiling","celery","cement","census","century","cereal","certain","chair",
    "chalk","champion","change","chaos","chapter","charge","chase","cheap","check","cheese",
    "cherry","chicken","chief","child","chimney","choice","choose","chunk","churn","circle",
    "citizen","city","civil","claim","clap","clarify","claw","clay","clean","clerk","clever",
    "click","client","cliff","climb","clinic","clip","clock","close","cloth","cloud","clown",
    "cluster","coach","coconut","code","coffee","coil","collect","color","column","combine",
    "come","comfort","comic","common","company","concert","conduct","confirm","congress",
    "connect","consider","control","convince","cook","cool","copper","coral","core","corn",
    "correct","cost","cotton","couch","country","couple","course","cousin","cover","coyote",
    "crack","cradle","craft","crane","crash","crater","crawl","crazy","cream","credit","creek",
    "crew","cricket","crime","crisp","critic","crop","cross","crouch","crowd","crucial","cruel",
    "cruise","crumble","crush","crystal","cube","culture","cupboard","curious","current",
    "curtain","curve","cushion","custom","cycle","damage","dance","danger","daring","dash",
    "daughter","dawn","debate","debris","decade","december","decide","decline","decorate",
    "decrease","deer","defense","define","defy","degree","delay","deliver","demand","demise",
    "denial","dentist","deny","depart","depend","deposit","depth","deputy","derive","describe",
    "desert","design","detail","detect","develop","device","devote","diagram","diamond","diary",
    "diesel","diet","differ","digital","dignity","dilemma","dinner","dinosaur","direct","dirt",
    "disagree","discover","disease","dish","dismiss","disorder","display","distance","divert",
    "divide","divorce","dizzy","doctor","document","dolphin","domain","donate","donkey","donor",
    "door","dose","double","dove","draft","dragon","drama","drastic","dream","dress","drift",
    "drink","drip","drive","drop","drum","dry","duck","dumb","dune","during","dust","dutch",
    "dwarf","dynamic","eager","eagle","early","earn","earth","easily","east","easy","echo",
    "ecology","economy","edge","edit","educate","effort","eight","either","elbow","elder",
    "electric","elegant","element","elephant","elevator","elite","else","embark","embody",
    "embrace","emerge","emotion","employ","empower","empty","enable","enact","end","endless",
    "endorse","enemy","energy","enforce","engage","engine","enhance","enjoy","enlist","enough",
    "enrich","enroll","ensure","enter","entire","entry","envelope","episode","equal","equip",
    "erode","erosion","error","erupt","escape","essay","essence","estate","eternal","evidence",
    "evil","evolve","exact","example","excess","exchange","excite","exclude","excuse","execute",
    "exercise","exhaust","exhibit","exile","exist","exit","exotic","expand","expect","expire",
    "explain","expose","express","extend","extra","eyebrow","fabric","face","faculty","fade",
    "faint","faith","fall","false","fame","family","famous","fancy","fantasy","farm","fashion",
    "fatal","father","fatigue","fault","favorite","feature","february","federal","fee","feed",
    "feel","female","fence","festival","fetch","fever","fiction","field","figure","file","film",
    "filter","final","find","finger","finish","fire","firm","fiscal","fish","fitness","flag",
    "flame","flash","flat","flavor","flee","flight","flip","float","flock","floor","flower",
    "fluid","flush","fly","foam","focus","follow","food","foot","force","forest","forget",
    "fork","fortune","forum","forward","fossil","foster","found","fox","fragile","frame",
    "frequent","fresh","friend","fringe","frog","front","frost","frown","frozen","fruit","fuel",
    "fun","funny","furnace","fury","future","gadget","galaxy","gallery","game","garage",
    "garbage","garden","garlic","garment","gather","gauge","gaze","general","genius","genre",
    "gentle","genuine","gesture","ghost","giant","gift","giggle","ginger","giraffe","glad",
    "glance","glare","glass","glide","glimpse","globe","gloom","glory","glove","glow","glue",
    "goat","goddess","gold","good","goose","gorilla","gospel","gossip","govern","gown","grab",
    "grace","grain","grant","grape","grass","gravity","great","green","grid","grief","grit",
    "grocery","group","grow","grunt","guard","guess","guide","guilt","guitar","gun","gym",
    "habit","hair","half","hammer","hamster","hand","happy","harbor","hard","harsh","harvest",
    "hat","hawk","hazard","head","health","heart","heavy","hedgehog","height","hello","helmet",
    "help","hero","hidden","high","hill","hint","hire","history","hobby","hockey","hold","hole",
    "holiday","hollow","home","honey","hood","hope","horn","horror","horse","hospital","host",
    "hotel","hour","hover","hub","huge","human","humble","humor","hundred","hungry","hunt",
    "hurdle","hurry","hurt","husband","hybrid","ice","icon","idea","identify","idle","ignore",
    "image","imitate","immense","immune","impact","impose","improve","impulse","inch","include",
    "income","increase","index","indicate","indoor","industry","infant","inflict","inform",
    "initial","inject","inmate","inner","innocent","input","inquiry","insane","insect","inside",
    "inspire","install","intact","interest","invest","invite","involve","iron","island","isolate",
    "issue","item","ivory","jacket","jaguar","january","jazz","jealous","jelly","jewel","job",
    "join","joke","journey","joy","judge","juice","jump","jungle","junior","junk","just",
    "kangaroo","keen","keep","kernel","key","kick","kidney","kind","kingdom","kiss","kitchen",
    "kite","kitten","kiwi","knee","knife","knock","know","label","labor","ladder","lady","lake",
    "lamp","language","laptop","large","later","latin","laugh","laundry","lava","lawn","lawsuit",
    "layer","lazy","leader","leaf","learn","leave","lecture","left","legend","leisure","lemon",
    "length","lens","leopard","lesson","letter","level","liberty","library","license","life",
    "lift","light","like","limb","limit","link","lion","liquid","list","little","live","lizard",
    "load","loan","lobster","local","lock","logic","lonely","long","loop","lottery","loud",
    "lounge","love","loyal","lucky","luggage","lumber","lunar","lunch","luxury","lyrics",
    "machine","mad","magic","magnet","maid","mail","major","make","mammal","manage","mandate",
    "mango","mansion","manual","maple","marble","march","margin","marine","market","marriage",
    "mask","mass","master","match","material","matrix","matter","maximum","maze","meadow",
    "mean","measure","media","melody","member","memory","mention","menu","mercy","merge",
    "merit","merry","mesh","message","metal","method","middle","midnight","milk","million",
    "mimic","mind","minimum","minor","minute","miracle","mirror","misery","miss","mistake",
    "mix","model","modify","moment","monitor","monkey","monster","month","moon","moral","more",
    "morning","mosquito","mother","motion","motor","mountain","mouse","move","movie","much",
    "muffin","mule","multiply","muscle","museum","mushroom","music","must","mutual","myself",
    "mystery","myth","naive","name","napkin","narrow","nasty","nation","nature","near","neck",
    "need","negative","neglect","neither","nephew","nerve","nest","net","network","neutral",
    "never","news","next","nice","night","noble","noise","nominee","normal","north","nose",
    "notable","nothing","notice","novel","now","nuclear","number","nurse","nut","oak","obey",
    "object","oblige","obscure","observe","obtain","obvious","occur","ocean","october","odor",
    "offer","office","often","olive","olympic","omit","once","one","onion","online","only",
    "open","opera","opinion","oppose","option","orange","orbit","orchard","order","ordinary",
    "organ","orient","original","orphan","ostrich","other","outdoor","outer","output","outside",
    "oval","oven","over","own","owner","oxygen","oyster","ozone","pact","paddle","page","pair",
    "palace","palm","panda","panel","panic","panther","paper","parade","parent","park","parrot",
    "party","pass","patch","path","patient","patrol","pattern","pause","pave","payment","peace",
    "peanut","pear","peasant","pelican","pen","penalty","pencil","people","pepper","perfect",
    "permit","person","pet","phone","photo","phrase","physical","piano","picnic","picture",
    "piece","pig","pigeon","pill","pilot","pink","pioneer","pipe","pistol","pitch","pizza",
    "place","planet","plastic","plate","play","please","pledge","pluck","plug","plunge","poem",
    "poet","point","polar","pole","police","pond","pony","pool","popular","portion","position",
    "possible","post","potato","pottery","poverty","powder","power","practice","praise","predict",
    "prefer","prepare","present","pretty","prevent","price","pride","primary","print","priority",
    "prison","private","prize","problem","process","produce","profit","program","project",
    "promote","proof","property","prosper","protect","proud","provide","public","pudding",
    "pull","pulp","pulse","pumpkin","punch","pupil","puppy","purchase","purity","purpose",
    "purse","push","puzzle","pyramid","quality","quantum","quarter","question","quick","quit",
    "quiz","quote","rabbit","raccoon","race","rack","radar","radio","rail","rain","raise",
    "rally","ramp","ranch","random","range","rapid","rare","rate","rather","raven","raw",
    "razor","ready","real","reason","rebel","rebuild","recall","receive","recipe","record",
    "recycle","reduce","reflect","reform","region","regret","regular","reject","relax","release",
    "relief","rely","remain","remember","remind","remove","render","renew","rent","reopen",
    "repair","repeat","replace","report","require","rescue","resemble","resist","resource",
    "response","result","retire","retreat","return","reunion","reveal","review","reward","rhythm",
    "rich","ride","rifle","right","rigid","ring","riot","ripple","risk","ritual","rival","river",
    "road","roast","robot","robust","rocket","romance","roof","rookie","room","rose","rotate",
    "rough","round","route","royal","rubber","rude","rug","rule","run","runway","rural","sad",
    "saddle","sadness","safe","sail","salad","salmon","salon","salt","salute","same","sample",
    "sand","satisfy","satoshi","sauce","sausage","save","scale","scan","scare","scatter","scene",
    "scheme","school","science","scissors","scorpion","scout","scrap","screen","script","scrub",
    "search","season","second","secret","section","security","seed","seek","segment","select",
    "sell","seminar","senior","sense","sentence","series","service","session","settle","setup",
    "seven","shadow","shaft","shallow","share","shed","shell","sheriff","shield","shift","shine",
    "ship","shiver","shock","shoe","shoot","shop","short","shoulder","shove","shrimp","shrug",
    "shuffle","shy","sibling","sick","side","siege","sight","sign","silent","silk","silly",
    "silver","similar","simple","since","sing","siren","sister","situate","six","size","skate",
    "sketch","ski","skill","skin","skirt","skull","slab","slam","sleep","slender","slice",
    "slide","slight","slim","slogan","slot","slow","slush","small","smart","smile","smoke",
    "smooth","snack","snake","snap","sniff","snow","soap","soccer","social","sock","soda",
    "soft","solar","soldier","solid","solution","someone","song","soon","sorry","sort","soul",
    "sound","soup","source","south","space","spare","spatial","spawn","speak","special","speed",
    "spell","spend","sphere","spice","spider","spike","spin","spirit","split","sponsor","spoon",
    "sport","spot","spray","spread","spring","spy","square","squeeze","squirrel","stable",
    "stadium","staff","stage","stairs","stamp","stand","start","state","stay","steak","steel",
    "stem","step","stereo","stick","still","sting","stock","stomach","stone","stool","story",
    "stove","strategy","street","strike","strong","struggle","student","stuff","stumble","style",
    "subject","submit","subway","success","such","sudden","suffer","sugar","suggest","suit",
    "summer","sun","sunny","sunset","super","supply","supreme","sure","surface","surge",
    "surprise","surround","survey","suspect","sustain","swallow","swamp","swap","swarm","sweet",
    "swim","swing","switch","sword","symbol","symptom","syrup","system","table","tackle","tag",
    "tail","talent","talk","tank","tape","target","task","taste","tattoo","taxi","teach","team",
    "tell","ten","tenant","tennis","tent","term","test","text","thank","that","theme","then",
    "theory","there","they","thing","this","thought","three","thrive","throw","thumb","thunder",
    "ticket","tide","tiger","tilt","timber","time","tiny","tip","tired","tissue","title","toast",
    "tobacco","today","toddler","together","toilet","token","tomato","tomorrow","tone","tongue",
    "tonight","tool","tooth","top","topic","topple","torch","tornado","tortoise","toss","total",
    "tourist","toward","tower","town","toy","track","trade","traffic","tragic","train","transfer",
    "trap","trash","travel","tray","treat","tree","trend","trial","tribe","trick","trigger",
    "trim","trip","trophy","trouble","truck","true","truly","trumpet","trust","truth","try",
    "tube","tuna","tunnel","turkey","turn","turtle","twelve","twenty","twice","twin","twist",
    "type","typical","ugly","umbrella","unable","unaware","uncle","uncover","under","undo",
    "unfair","unfold","unhappy","uniform","union","unique","unit","universe","unknown","unlock",
    "until","unusual","unveil","update","upgrade","uphold","upon","upper","upset","urban","usage",
    "use","used","useful","useless","usual","utility","vacant","vacuum","vague","valid","valley",
    "valve","van","vanish","vapor","various","vast","vault","vehicle","velvet","vendor","venture",
    "venue","verb","verify","version","very","vessel","veteran","viable","vibrant","vicious",
    "victory","video","view","village","vintage","violin","virtual","virus","visa","visit",
    "visual","vital","vivid","vocal","voice","void","volcano","volume","vote","voyage","wage",
    "wagon","wait","walk","wall","walnut","want","warfare","warm","warrior","wash","wasp",
    "waste","water","wave","way","wealth","weapon","wear","weasel","weather","web","wedding",
    "weekend","weird","welcome","west","wet","whale","what","wheat","wheel","when","where",
    "whip","whisper","wide","width","wife","wild","will","win","window","wine","wing","wink",
    "winner","winter","wire","wisdom","wise","wish","witness","wolf","woman","wonder","wood",
    "wool","word","work","world","worry","worth","wrap","wreck","wrestle","wrist","write",
    "wrong","yard","year","yellow","young","youth","zebra","zero","zone","zoo",
]


@bp.get("/api/passhash")
@login_required
def api_password_hash():
    mode = (request.args.get("mode") or "password").strip().lower()

    if mode in ("generate", "password"):
        length = min(max(int(request.args.get("length") or 20), 8), 128)
        chars_param = (request.args.get("chars") or "lower,upper,digits,symbols").strip()
        parts = [p.strip().lower() for p in chars_param.split(",") if p.strip()]
        min_numbers = min(max(int(request.args.get("min_numbers") or 0), 0), 9)
        min_symbols = min(max(int(request.args.get("min_symbols") or 0), 0), 9)
        no_ambiguous = request.args.get("no_ambiguous", "").lower() in ("1", "true", "yes")

        ambiguous = set("l1IO0")
        lower_chars = string.ascii_lowercase
        upper_chars = string.ascii_uppercase
        digit_chars = string.digits
        symbol_chars = string.punctuation
        if no_ambiguous:
            lower_chars = "".join(c for c in lower_chars if c not in ambiguous)
            upper_chars = "".join(c for c in upper_chars if c not in ambiguous)
            digit_chars = "".join(c for c in digit_chars if c not in ambiguous)

        charset = ""
        if "lower" in parts:
            charset += lower_chars
        if "upper" in parts:
            charset += upper_chars
        if "digits" in parts:
            charset += digit_chars
        if "symbols" in parts:
            charset += symbol_chars
        if not charset:
            charset = lower_chars + upper_chars + digit_chars + symbol_chars

        # Ensure minimum counts are met
        required = []
        if min_numbers > 0 and digit_chars:
            required.extend(secrets.choice(digit_chars) for _ in range(min_numbers))
        if min_symbols > 0 and symbol_chars:
            required.extend(secrets.choice(symbol_chars) for _ in range(min_symbols))

        remaining = max(0, length - len(required))
        password_chars = list(required) + [secrets.choice(charset) for _ in range(remaining)]
        # Shuffle so required chars aren't always at the start
        import random as _rng
        _rng.SystemRandom().shuffle(password_chars)
        password = "".join(password_chars[:length])

        try:
            entry = PasswordHistory(user_id=current_user.id, password=password, mode="password", length=len(password))
            db.session.add(entry)
            db.session.commit()
        except Exception:
            db.session.rollback()

        return jsonify({
            "ok": True,
            "mode": "password",
            "password": password,
            "length": len(password),
            "hashes": {
                "md5": hashlib.md5(password.encode()).hexdigest(),
                "sha1": hashlib.sha1(password.encode()).hexdigest(),
                "sha256": hashlib.sha256(password.encode()).hexdigest(),
                "sha512": hashlib.sha512(password.encode()).hexdigest(),
            },
        })

    elif mode == "passphrase":
        num_words = min(max(int(request.args.get("words") or 4), 3), 10)
        separator = request.args.get("separator", "-")
        capitalize = request.args.get("capitalize", "").lower() in ("1", "true", "yes")
        include_number = request.args.get("include_number", "").lower() in ("1", "true", "yes")

        words = [secrets.choice(_PASSPHRASE_WORDS) for _ in range(num_words)]
        if capitalize:
            words = [w.capitalize() for w in words]
        if include_number:
            # Append a random digit to a random word
            idx = secrets.randbelow(num_words)
            words[idx] = words[idx] + str(secrets.randbelow(10))

        passphrase = separator.join(words)

        try:
            entry = PasswordHistory(user_id=current_user.id, password=passphrase, mode="passphrase", length=len(passphrase))
            db.session.add(entry)
            db.session.commit()
        except Exception:
            db.session.rollback()

        return jsonify({
            "ok": True,
            "mode": "passphrase",
            "password": passphrase,
            "length": len(passphrase),
            "words": num_words,
            "hashes": {
                "md5": hashlib.md5(passphrase.encode()).hexdigest(),
                "sha1": hashlib.sha1(passphrase.encode()).hexdigest(),
                "sha256": hashlib.sha256(passphrase.encode()).hexdigest(),
                "sha512": hashlib.sha512(passphrase.encode()).hexdigest(),
            },
        })

    elif mode == "hash":
        text = request.args.get("text") or ""
        if not text:
            return jsonify({"ok": False, "error": "Please enter text to hash."}), 400
        return jsonify({
            "ok": True,
            "mode": "hash",
            "text": text,
            "hashes": {
                "md5": hashlib.md5(text.encode()).hexdigest(),
                "sha1": hashlib.sha1(text.encode()).hexdigest(),
                "sha256": hashlib.sha256(text.encode()).hexdigest(),
                "sha512": hashlib.sha512(text.encode()).hexdigest(),
            },
        })
    else:
        return jsonify({"ok": False, "error": "Invalid mode."}), 400


@bp.get("/api/virustotal")
@login_required
def api_virustotal():
    import urllib.request
    import urllib.error

    settings = _get_settings()
    api_key = getattr(settings, "virustotal_api_key", None)
    if not api_key:
        return jsonify({"ok": False, "error": "VirusTotal API key not configured. Ask an admin to add it in Settings."}), 400

    query = (request.args.get("query") or "").strip()
    qtype = (request.args.get("type") or "domain").strip().lower()
    if not query:
        return jsonify({"ok": False, "error": "Please enter a value to look up."}), 400

    if qtype not in ("domain", "ip", "url", "hash"):
        return jsonify({"ok": False, "error": "Invalid lookup type."}), 400

    t0 = time.perf_counter()

    try:
        if qtype == "url":
            import base64
            url_id = base64.urlsafe_b64encode(query.encode()).decode().rstrip("=")
            vt_url = f"https://www.virustotal.com/api/v3/urls/{url_id}"
        elif qtype == "hash":
            vt_url = f"https://www.virustotal.com/api/v3/files/{query}"
        elif qtype == "ip":
            vt_url = f"https://www.virustotal.com/api/v3/ip_addresses/{query}"
        else:
            vt_url = f"https://www.virustotal.com/api/v3/domains/{query}"

        req = urllib.request.Request(vt_url, headers={"x-apikey": api_key, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            import json as _json
            raw = _json.loads(resp.read().decode("utf-8", errors="replace"))

        ms = int((time.perf_counter() - t0) * 1000)
        attrs = raw.get("data", {}).get("attributes", {})
        stats = attrs.get("last_analysis_stats", {})
        results = attrs.get("last_analysis_results", {})

        # Build a compact summary of detections
        detections = []
        for engine, info in sorted(results.items()):
            cat = info.get("category", "undetected")
            if cat in ("malicious", "suspicious"):
                detections.append({"engine": engine, "category": cat, "result": info.get("result", "")})

        summary = {
            "harmless": stats.get("harmless", 0),
            "malicious": stats.get("malicious", 0),
            "suspicious": stats.get("suspicious", 0),
            "undetected": stats.get("undetected", 0),
            "timeout": stats.get("timeout", 0),
        }
        total_engines = sum(summary.values())

        out = {
            "ok": True,
            "query": query,
            "type": qtype,
            "duration_ms": ms,
            "summary": summary,
            "total_engines": total_engines,
            "detections": detections,
        }

        # Add type-specific metadata
        if qtype == "domain":
            out["reputation"] = attrs.get("reputation")
            out["registrar"] = attrs.get("registrar")
            out["creation_date"] = attrs.get("creation_date")
            out["categories"] = attrs.get("categories", {})
            whois = attrs.get("whois", "")
            out["whois_snippet"] = whois[:500] if whois else None
        elif qtype == "ip":
            out["reputation"] = attrs.get("reputation")
            out["country"] = attrs.get("country")
            out["as_owner"] = attrs.get("as_owner")
            out["asn"] = attrs.get("asn")
            out["network"] = attrs.get("network")
        elif qtype == "hash":
            out["file_name"] = attrs.get("meaningful_name") or attrs.get("names", [""])[0] if attrs.get("names") else None
            out["file_type"] = attrs.get("type_description")
            out["file_size"] = attrs.get("size")
            out["sha256"] = attrs.get("sha256")
            out["md5"] = attrs.get("md5")
        elif qtype == "url":
            out["final_url"] = attrs.get("last_final_url") or attrs.get("url")
            out["title"] = attrs.get("title")
            out["categories"] = attrs.get("categories", {})

        return jsonify(out)

    except urllib.error.HTTPError as e:
        ms = int((time.perf_counter() - t0) * 1000)
        if e.code == 404:
            return jsonify({"ok": False, "query": query, "type": qtype, "duration_ms": ms, "error": "Not found in VirusTotal database."}), 200
        elif e.code == 401:
            return jsonify({"ok": False, "error": "Invalid VirusTotal API key."}), 200
        elif e.code == 429:
            return jsonify({"ok": False, "error": "VirusTotal rate limit exceeded. Try again in a minute."}), 200
        return jsonify({"ok": False, "query": query, "type": qtype, "duration_ms": ms, "error": f"VirusTotal API error: {e.code}"}), 200
    except Exception as e:
        ms = int((time.perf_counter() - t0) * 1000)
        return jsonify({"ok": False, "query": query, "type": qtype, "duration_ms": ms, "error": str(e)}), 200


@bp.post("/api/virustotal/upload")
@login_required
def api_virustotal_upload():
    import urllib.request
    import urllib.error

    settings = _get_settings()
    api_key = getattr(settings, "virustotal_api_key", None)
    if not api_key:
        return jsonify({"ok": False, "error": "VirusTotal API key not configured. Ask an admin to add it in Settings."}), 400

    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"ok": False, "error": "No file selected."}), 400

    # VT free tier limit: 32 MB
    file_data = f.read()
    if len(file_data) > 32 * 1024 * 1024:
        return jsonify({"ok": False, "error": "File too large. Maximum 32 MB."}), 400

    t0 = time.perf_counter()
    try:
        import uuid
        boundary = uuid.uuid4().hex
        filename = f.filename or "upload"

        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            f"Content-Type: application/octet-stream\r\n\r\n"
        ).encode("utf-8") + file_data + f"\r\n--{boundary}--\r\n".encode("utf-8")

        req = urllib.request.Request(
            "https://www.virustotal.com/api/v3/files",
            data=body,
            method="POST",
            headers={
                "x-apikey": api_key,
                "Accept": "application/json",
                "Content-Type": f"multipart/form-data; boundary={boundary}",
            },
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            import json as _json
            raw = _json.loads(resp.read().decode("utf-8", errors="replace"))

        ms = int((time.perf_counter() - t0) * 1000)
        analysis_id = raw.get("data", {}).get("id")
        if not analysis_id:
            return jsonify({"ok": False, "error": "Upload succeeded but no analysis ID returned.", "duration_ms": ms}), 200

        return jsonify({
            "ok": True,
            "analysis_id": analysis_id,
            "filename": filename,
            "size": len(file_data),
            "duration_ms": ms,
        })

    except urllib.error.HTTPError as e:
        ms = int((time.perf_counter() - t0) * 1000)
        body_text = ""
        try:
            body_text = e.read().decode("utf-8", errors="replace")[:500]
        except Exception:
            pass
        if e.code == 401:
            return jsonify({"ok": False, "error": "Invalid VirusTotal API key."}), 200
        elif e.code == 429:
            return jsonify({"ok": False, "error": "VirusTotal rate limit exceeded. Try again in a minute."}), 200
        return jsonify({"ok": False, "error": f"VirusTotal API error {e.code}: {body_text}", "duration_ms": ms}), 200
    except Exception as e:
        ms = int((time.perf_counter() - t0) * 1000)
        return jsonify({"ok": False, "error": str(e), "duration_ms": ms}), 200


@bp.get("/api/virustotal/analysis")
@login_required
def api_virustotal_analysis():
    import urllib.request
    import urllib.error

    settings = _get_settings()
    api_key = getattr(settings, "virustotal_api_key", None)
    if not api_key:
        return jsonify({"ok": False, "error": "VirusTotal API key not configured."}), 400

    analysis_id = (request.args.get("id") or "").strip()
    if not analysis_id:
        return jsonify({"ok": False, "error": "Missing analysis ID."}), 400

    try:
        vt_url = f"https://www.virustotal.com/api/v3/analyses/{analysis_id}"
        req = urllib.request.Request(vt_url, headers={"x-apikey": api_key, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            import json as _json
            raw = _json.loads(resp.read().decode("utf-8", errors="replace"))

        attrs = raw.get("data", {}).get("attributes", {})
        status = attrs.get("status", "queued")
        stats = attrs.get("stats", {})
        results = attrs.get("results", {})

        detections = []
        for engine, info in sorted(results.items()):
            cat = info.get("category", "undetected")
            if cat in ("malicious", "suspicious"):
                detections.append({"engine": engine, "category": cat, "result": info.get("result", "")})

        summary = {
            "harmless": stats.get("harmless", 0),
            "malicious": stats.get("malicious", 0),
            "suspicious": stats.get("suspicious", 0),
            "undetected": stats.get("undetected", 0),
            "timeout": stats.get("timeout", 0),
        }
        total_engines = sum(summary.values())

        # Get the file hash for linking to VT
        file_info = attrs.get("meta", {}).get("file_info", {})
        sha256 = file_info.get("sha256") or ""

        return jsonify({
            "ok": True,
            "status": status,
            "summary": summary,
            "total_engines": total_engines,
            "detections": detections,
            "sha256": sha256,
        })

    except urllib.error.HTTPError as e:
        if e.code == 404:
            return jsonify({"ok": False, "error": "Analysis not found."}), 200
        return jsonify({"ok": False, "error": f"VirusTotal API error: {e.code}"}), 200
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 200


@bp.post("/domains/<int:domain_id>/delete")
@login_required
def delete_domain(domain_id: int):
    d = Domain.query.get_or_404(domain_id)
    db.session.delete(d)
    db.session.commit()
    flash("Domain removed.", "success")
    nxt = _safe_next_url(request.form.get("next") or request.args.get("next"))
    return redirect(nxt or url_for("main.domains"))


@bp.post("/domains/delete_bulk")
@login_required
def delete_domains_bulk():
    nxt = _safe_next_url(request.form.get("next") or request.args.get("next"))
    raw_ids = request.form.getlist("domain_id")
    domain_ids: list[int] = []
    for v in raw_ids:
        try:
            domain_ids.append(int(v))
        except Exception:
            continue

    if not domain_ids:
        flash("No domains selected.", "warning")
        return redirect(nxt or url_for("main.domains"))

    domains = Domain.query.filter(Domain.id.in_(domain_ids)).all()
    if not domains:
        flash("No domains selected.", "warning")
        return redirect(nxt or url_for("main.domains"))

    removed = 0
    for d in domains:
        db.session.delete(d)
        removed += 1
    db.session.commit()

    flash(f"Removed {removed} domain(s).", "success")
    return redirect(nxt or url_for("main.domains"))


@bp.post("/check")
@login_required
def run_checks():
    nxt = _safe_next_url(request.form.get("next") or request.args.get("next"))
    raw_ids = request.form.getlist("domain_id")
    domain_ids: list[int] | None = None
    if raw_ids:
        parsed_ids: list[int] = []
        for v in raw_ids:
            try:
                parsed_ids.append(int(v))
            except Exception:
                continue
        domain_ids = parsed_ids or None

    app = current_app._get_current_object()
    if not trigger_ui_cycle(app, domain_ids=domain_ids):
        active = _active_scheduler_run()
        if active:
            return redirect(url_for("main.bulk_run_detail", run_id=active.id))
        flash("A check is already in progress.", "warning")
        return redirect(nxt or url_for("main.domains"))

    if domain_ids and len(domain_ids) == 1:
        flash("Check started.", "success")
    elif domain_ids:
        flash(f"Checks started ({len(domain_ids)} domains).", "success")
    else:
        flash("Checks started.", "success")
    return redirect(nxt or url_for("main.domains"))


@bp.get("/domains/<int:domain_id>")
@login_required
def domain_detail(domain_id: int):
    d = Domain.query.get_or_404(domain_id)
    runs = (
        CheckRun.query.filter_by(domain_id=d.id)
        .order_by(CheckRun.started_at.desc())
        .limit(20)
        .all()
    )

    run_checklists: dict[int, list[dict] | None] = {}
    for r in runs:
        parsed = _parse_result_json(r.result_json)
        run_checklists[r.id] = _checklist_from_result(parsed) if parsed else None

    latest = runs[0] if runs else None
    latest_parsed = _parse_result_json(latest.result_json) if latest else None
    latest_checklist = _checklist_from_result(latest_parsed) if latest_parsed else None

    return render_template(
        "domain_detail.html",
        domain=d,
        runs=runs,
        latest_run=latest,
        latest_result=latest_parsed,
        latest_checklist=latest_checklist,
        run_checklists=run_checklists,
    )


@bp.get("/runs/<int:run_id>")
@login_required
def run_detail(run_id: int):
    run = CheckRun.query.get_or_404(run_id)
    parsed = _parse_result_json(run.result_json)
    checklist = _checklist_from_result(parsed) if parsed else None
    return render_template("run_detail.html", run=run, checklist=checklist, result=parsed)


# ══════════════════════════════════════════════════════════════
# QOL: API Key Management
# ══════════════════════════════════════════════════════════════

@bp.get("/api/keys")
@login_required
def api_keys_list():
    keys = ApiKey.query.filter_by(user_id=current_user.id).order_by(ApiKey.created_at.desc()).all()
    return jsonify({
        "ok": True,
        "keys": [
            {
                "id": k.id,
                "name": k.name,
                "prefix": k.prefix,
                "created_at": k.created_at.strftime("%Y-%m-%d %H:%M"),
                "last_used_at": k.last_used_at.strftime("%Y-%m-%d %H:%M") if k.last_used_at else None,
                "is_active": k.is_active,
            }
            for k in keys
        ],
    })


@bp.post("/api/keys")
@login_required
def api_keys_create():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name or len(name) > 64:
        return jsonify({"ok": False, "error": "Name is required (max 64 chars)."}), 400

    raw_key = "itk_" + secrets.token_hex(24)
    prefix = raw_key[:8]
    key_hash = hashlib.sha256(raw_key.encode()).hexdigest()

    ak = ApiKey(user_id=current_user.id, name=name, key_hash=key_hash, prefix=prefix)
    db.session.add(ak)
    db.session.commit()
    return jsonify({"ok": True, "key": raw_key, "id": ak.id, "prefix": prefix})


@bp.post("/api/keys/<int:key_id>/revoke")
@login_required
def api_keys_revoke(key_id: int):
    ak = ApiKey.query.filter_by(id=key_id, user_id=current_user.id).first_or_404()
    ak.is_active = False
    db.session.commit()
    return jsonify({"ok": True})


@bp.delete("/api/keys/<int:key_id>")
@login_required
def api_keys_delete(key_id: int):
    ak = ApiKey.query.filter_by(id=key_id, user_id=current_user.id).first_or_404()
    db.session.delete(ak)
    db.session.commit()
    return jsonify({"ok": True})


# ══════════════════════════════════════════════════════════════
# QOL: Domain Tags
# ══════════════════════════════════════════════════════════════

@bp.get("/api/tags")
@login_required
def tags_list():
    tags = DomainTag.query.order_by(DomainTag.name).all()
    return jsonify({
        "ok": True,
        "tags": [{"id": t.id, "name": t.name, "color": t.color, "count": len(t.domains)} for t in tags],
    })


@bp.post("/api/tags")
@login_required
def tags_create():
    if not getattr(current_user, "is_admin", False):
        return jsonify({"ok": False, "error": "Admin only."}), 403
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    color = (data.get("color") or "#6366f1").strip()
    if not name or len(name) > 64:
        return jsonify({"ok": False, "error": "Name required (max 64 chars)."}), 400
    if not _re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        return jsonify({"ok": False, "error": "Invalid color (use #RRGGBB)."}), 400
    existing = DomainTag.query.filter_by(name=name).first()
    if existing:
        return jsonify({"ok": False, "error": "Tag already exists."}), 400
    tag = DomainTag(name=name, color=color)
    db.session.add(tag)
    db.session.commit()
    return jsonify({"ok": True, "tag": {"id": tag.id, "name": tag.name, "color": tag.color}})


@bp.delete("/api/tags/<int:tag_id>")
@login_required
def tags_delete(tag_id: int):
    if not getattr(current_user, "is_admin", False):
        return jsonify({"ok": False, "error": "Admin only."}), 403
    tag = DomainTag.query.get_or_404(tag_id)
    db.session.delete(tag)
    db.session.commit()
    return jsonify({"ok": True})


@bp.post("/api/domains/<int:domain_id>/tags")
@login_required
def domain_tags_update(domain_id: int):
    d = Domain.query.get_or_404(domain_id)
    data = request.get_json(silent=True) or {}
    tag_ids = data.get("tag_ids", [])
    if not isinstance(tag_ids, list) or not all(isinstance(x, int) for x in tag_ids):
        return jsonify({"ok": False, "error": "tag_ids must be a list of integers."}), 400
    tags = DomainTag.query.filter(DomainTag.id.in_(tag_ids)).all() if tag_ids else []
    d.tags = tags
    db.session.commit()
    return jsonify({"ok": True, "tags": [{"id": t.id, "name": t.name, "color": t.color} for t in d.tags]})


# ══════════════════════════════════════════════════════════════
# QOL: Health Alerts
# ══════════════════════════════════════════════════════════════

@bp.get("/api/health-alerts")
@login_required
def health_alerts_list():
    alerts = (
        HealthAlert.query
        .join(Domain)
        .order_by(HealthAlert.created_at.desc())
        .limit(50)
        .all()
    )
    return jsonify({
        "ok": True,
        "alerts": [
            {
                "id": a.id,
                "domain": a.domain.name,
                "domain_id": a.domain_id,
                "old_health": a.old_health,
                "new_health": a.new_health,
                "created_at": a.created_at.strftime("%Y-%m-%d %H:%M"),
                "acknowledged": a.acknowledged,
            }
            for a in alerts
        ],
        "unread": sum(1 for a in alerts if not a.acknowledged),
    })


@bp.post("/api/health-alerts/acknowledge")
@login_required
def health_alerts_ack():
    data = request.get_json(silent=True) or {}
    alert_ids = data.get("ids", [])
    if not isinstance(alert_ids, list) or not all(isinstance(x, int) for x in alert_ids):
        return jsonify({"ok": False, "error": "ids must be a list of integers."}), 400
    if alert_ids:
        HealthAlert.query.filter(HealthAlert.id.in_(alert_ids)).update(
            {"acknowledged": True}, synchronize_session=False
        )
    else:
        HealthAlert.query.filter_by(acknowledged=False).update(
            {"acknowledged": True}, synchronize_session=False
        )
    db.session.commit()
    return jsonify({"ok": True})


# ══════════════════════════════════════════════════════════════
# QOL: Domain Ordering
# ══════════════════════════════════════════════════════════════

@bp.post("/api/domains/reorder")
@login_required
def domains_reorder():
    data = request.get_json(silent=True) or {}
    order = data.get("order", [])
    if not isinstance(order, list):
        return jsonify({"ok": False, "error": "order must be a list of domain IDs."}), 400
    if not all(isinstance(x, int) for x in order):
        return jsonify({"ok": False, "error": "All IDs must be integers."}), 400
    if len(order) > 10000:
        return jsonify({"ok": False, "error": "Too many items."}), 400
    for idx, domain_id in enumerate(order):
        Domain.query.filter_by(id=domain_id).update({"sort_order": idx})
    db.session.commit()
    return jsonify({"ok": True})


# ══════════════════════════════════════════════════════════════
# QOL: Domain Check History
# ══════════════════════════════════════════════════════════════

@bp.get("/api/domains/<int:domain_id>/history")
@login_required
def domain_check_history(domain_id: int):
    d = Domain.query.get_or_404(domain_id)
    runs = (
        CheckRun.query.filter_by(domain_id=d.id)
        .order_by(CheckRun.started_at.desc())
        .limit(30)
        .all()
    )
    history = []
    for r in runs:
        parsed = _parse_result_json(r.result_json)
        checklist = _checklist_from_result(parsed) if parsed else None
        health = _overall_health_from_checklist(checklist)
        summary = (parsed or {}).get("summary") or {}
        history.append({
            "run_id": r.id,
            "started_at": r.started_at.strftime("%Y-%m-%d %H:%M"),
            "status": r.status,
            "health": health,
            "has_mx": summary.get("has_mx"),
            "has_spf": summary.get("has_spf"),
            "has_dmarc": summary.get("has_dmarc"),
            "tls_ok": summary.get("tls_ok"),
            "tls_days": summary.get("tls_days_remaining"),
        })
    return jsonify({"ok": True, "domain": d.name, "history": history})


# ══════════════════════════════════════════════════════════════
# QOL: Dashboard auto-refresh stats
# ══════════════════════════════════════════════════════════════

@bp.get("/api/dashboard-stats")
@login_required
def dashboard_stats():
    domains_list = Domain.query.all()
    stats = {"ok": 0, "warn": 0, "attention": 0, "unknown": 0, "not_checked": 0}
    try:
        for d in domains_list:
            latest = (
                CheckRun.query.filter_by(domain_id=d.id)
                .filter(CheckRun.finished_at.isnot(None))
                .order_by(CheckRun.started_at.desc())
                .first()
            )
            if not latest:
                stats["not_checked"] += 1
                continue
            parsed = _parse_result_json(latest.result_json)
            checklist = _checklist_from_result(parsed) if parsed else None
            h = _overall_health_from_checklist(checklist)
            if h == "ok":
                stats["ok"] += 1
            elif h == "warn":
                stats["warn"] += 1
            elif h == "attention":
                stats["attention"] += 1
            else:
                stats["unknown"] += 1
    except Exception:
        pass

    # Unread health alerts count
    unread_alerts = HealthAlert.query.filter_by(acknowledged=False).count()

    return jsonify({"ok": True, "stats": stats, "total": len(domains_list), "unread_alerts": unread_alerts})


# ══════════════════════════════════════════════════════════════
# QOL: Bulk CSV export for selected domains
# ══════════════════════════════════════════════════════════════

@bp.post("/api/domains/export-csv")
@login_required
def domains_export_csv():
    data = request.get_json(silent=True) or {}
    domain_ids = data.get("domain_ids", [])
    if not isinstance(domain_ids, list) or not all(isinstance(x, int) for x in domain_ids):
        return jsonify({"ok": False, "error": "domain_ids must be a list of integers."}), 400
    query = Domain.query
    if domain_ids:
        query = query.filter(Domain.id.in_(domain_ids))
    domains_list = query.order_by(Domain.name).all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Domain", "Created", "Tags", "Last Check", "Health"])
    for d in domains_list:
        latest = (
            CheckRun.query.filter_by(domain_id=d.id)
            .filter(CheckRun.finished_at.isnot(None))
            .order_by(CheckRun.started_at.desc())
            .first()
        )
        parsed = _parse_result_json(latest.result_json) if latest else None
        checklist = _checklist_from_result(parsed) if parsed else None
        health = _overall_health_from_checklist(checklist)
        tags_str = ", ".join(t.name for t in d.tags) if d.tags else ""
        last_check = latest.started_at.strftime("%Y-%m-%d %H:%M") if latest else "Never"
        writer.writerow([d.name, d.created_at.strftime("%Y-%m-%d"), tags_str, last_check, health])

    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=domains_export.csv"},
    )
