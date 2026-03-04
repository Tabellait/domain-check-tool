from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed

from flask import Flask
from sqlalchemy import text

from .checks import dumps_result, run_domain_checks
from .db import db
from .models import AppSettings, CheckRun, Domain, SchedulerRun
from .notifications import (
    build_email,
    evaluate_issues,
    parse_recipients,
    send_email,
    send_slack_webhook,
)

_thread: threading.Thread | None = None
_stop_event = threading.Event()
_cycle_lock = threading.Lock()


def _ensure_sqlite_columns() -> None:
    try:
        cols = db.session.execute(text("PRAGMA table_info(scheduler_run)")).fetchall()
        col_names = {row[1] for row in cols}
        if "report_json" not in col_names:
            db.session.execute(text("ALTER TABLE scheduler_run ADD COLUMN report_json TEXT"))
        cols = db.session.execute(text("PRAGMA table_info(check_run)")).fetchall()
        col_names = {row[1] for row in cols}
        if "scheduler_run_id" not in col_names:
            db.session.execute(text("ALTER TABLE check_run ADD COLUMN scheduler_run_id INTEGER"))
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


def _sleep_seconds(seconds: int) -> None:
    remaining = max(0, int(seconds))
    while remaining > 0 and not _stop_event.is_set():
        step = 1 if remaining > 1 else remaining
        _stop_event.wait(step)
        remaining -= step


def _get_settings() -> AppSettings | None:
    return AppSettings.query.order_by(AppSettings.id.asc()).first()


def _smtp_ready(s: AppSettings) -> bool:
    if not s.smtp_host:
        return False
    if not s.smtp_port:
        return False
    if not s.smtp_from_email:
        return False
    if not parse_recipients(s.notify_to_emails):
        return False
    if s.smtp_use_ssl and s.smtp_use_starttls:
        return False
    return True


def _slack_ready(s: AppSettings) -> bool:
    if not s.slack_enabled:
        return False
    if not s.slack_webhook_url:
        return False
    return True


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


def _run_one_domain(domain_name: str) -> tuple[dict | None, str | None]:
    try:
        return run_domain_checks(domain_name), None
    except Exception as e:
        return None, str(e)


def _run_cycle(app: Flask, *, source: str) -> None:
    started = datetime.utcnow()

    _ensure_sqlite_columns()
    runlog = SchedulerRun(source=source, status="running", started_at=started)
    db.session.add(runlog)
    db.session.commit()

    ok_count = 0
    err_count = 0
    processed = 0
    report_rows: list[dict] = []
    try:
        settings = _get_settings()
        if not settings:
            runlog.status = "error"
            runlog.error = "Missing settings"
            return

        domains = Domain.query.order_by(Domain.created_at.desc()).all()
        runlog.domains_total = int(len(domains))
        db.session.commit()

        workers = int(os.environ.get("DOMAINCHECK_WORKERS", "4") or 4)
        if workers < 1:
            workers = 1
        if workers > 20:
            workers = 20

        futures = {}
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for d in domains:
                if _stop_event.is_set():
                    break
                futures[ex.submit(_run_one_domain, d.name)] = d

            for fut in as_completed(futures):
                if _stop_event.is_set():
                    break
                d = futures[fut]
                domain_id = getattr(d, "id", None)
                domain_name = getattr(d, "name", None)
                if not domain_id or not domain_name:
                    continue

                result, err = fut.result()

                domain = Domain.query.get(domain_id)
                if not domain:
                    continue

                run = CheckRun(domain_id=domain.id, scheduler_run_id=runlog.id, status="running")
                db.session.add(run)
                db.session.flush()
                run_id = run.id
                db.session.commit()

                parsed: dict | None = None
                try:
                    if result is not None:
                        run.result_json = dumps_result(result)
                        run.status = "ok"
                        parsed = result
                    else:
                        run.status = "error"
                        run.error = err or "Unknown error"
                finally:
                    run.finished_at = datetime.utcnow()
                    db.session.commit()

                if run_id:
                    _purge_old_runs(domain.id, int(run_id))

                processed += 1
                if run.status == "ok":
                    ok_count += 1
                else:
                    err_count += 1

                runlog.domains_ok = int(ok_count)
                runlog.domains_error = int(err_count)
                db.session.commit()

                issues = evaluate_issues(parsed, run.status)
                if (not issues.ok) and (domain.last_alert_hash != issues.digest):
                    sent = False

                    if _slack_ready(settings):
                        try:
                            text = f"IT Tools: {domain.name} needs attention\n" + "\n".join(
                                f"- {l}" for l in issues.lines
                            )
                            send_slack_webhook(webhook_url=settings.slack_webhook_url or "", text=text)
                            sent = True
                        except Exception:
                            pass

                    if _smtp_ready(settings):
                        try:
                            msg = build_email(
                                app_name="IT Tools",
                                domain=domain.name,
                                issues=issues,
                                result=parsed,
                                status=run.status,
                            )

                            send_email(
                                smtp_host=settings.smtp_host or "",
                                smtp_port=int(settings.smtp_port or 25),
                                smtp_username=settings.smtp_username,
                                smtp_password=settings.smtp_password,
                                smtp_use_starttls=bool(settings.smtp_use_starttls),
                                smtp_use_ssl=bool(settings.smtp_use_ssl),
                                from_email=settings.smtp_from_email or "",
                                to_emails=parse_recipients(settings.notify_to_emails),
                                message=msg,
                            )
                            sent = True
                        except Exception:
                            pass

                    if sent:
                        domain.last_alert_hash = issues.digest
                        domain.last_alert_sent_at = datetime.utcnow()
                        try:
                            db.session.commit()
                        except Exception:
                            try:
                                db.session.rollback()
                            except Exception:
                                pass

                report_rows.append(
                    {
                        "domain": domain.name,
                        "domain_id": domain.id,
                        "run_id": int(run_id) if run_id else None,
                        "status": run.status,
                        "error": run.error,
                        "health": "ok" if issues.ok and run.status == "ok" else "attention",
                        "summary": (parsed or {}).get("summary") if parsed else {},
                        "issues": issues.lines,
                    }
                )

        runlog.status = "ok"
    except Exception as e:
        runlog.status = "error"
        runlog.error = str(e)
        try:
            db.session.rollback()
        except Exception:
            pass
    finally:
        if not runlog.domains_total:
            runlog.domains_total = int(processed)
        runlog.domains_ok = int(ok_count)
        runlog.domains_error = int(err_count)
        runlog.finished_at = datetime.utcnow()
        try:
            runlog.report_json = json.dumps({"rows": report_rows}, sort_keys=True)
        except Exception:
            runlog.report_json = None
        try:
            db.session.commit()
        except Exception:
            try:
                db.session.rollback()
            except Exception:
                pass


def trigger_manual_cycle(app: Flask) -> bool:
    if not _cycle_lock.acquire(blocking=False):
        return False

    def _runner() -> None:
        try:
            with app.app_context():
                _run_cycle(app, source="manual")
        finally:
            try:
                _cycle_lock.release()
            except Exception:
                pass

    t = threading.Thread(target=_runner, daemon=True, name="domaincheck-scheduler-manual")
    t.start()
    return True


def trigger_ui_cycle(app: Flask, domain_ids: list[int] | None = None) -> bool:
    if not _cycle_lock.acquire(blocking=False):
        return False

    def _runner() -> None:
        try:
            with app.app_context():
                _run_ui_cycle(app, source="manual-ui", domain_ids=domain_ids)
        finally:
            try:
                _cycle_lock.release()
            except Exception:
                pass

    t = threading.Thread(target=_runner, daemon=True, name="domaincheck-ui-cycle")
    t.start()
    return True


def _run_ui_cycle(app: Flask, *, source: str, domain_ids: list[int] | None) -> None:
    started = datetime.utcnow()

    _ensure_sqlite_columns()
    runlog = SchedulerRun(source=source, status="running", started_at=started)
    db.session.add(runlog)
    db.session.commit()

    ok_count = 0
    err_count = 0
    processed = 0
    report_rows: list[dict] = []
    try:
        if domain_ids:
            domains = Domain.query.filter(Domain.id.in_(domain_ids)).all()
        else:
            domains = Domain.query.order_by(Domain.created_at.desc()).all()

        runlog.domains_total = int(len(domains))
        db.session.commit()

        workers = int(os.environ.get("DOMAINCHECK_WORKERS", "4") or 4)
        if workers < 1:
            workers = 1
        if workers > 20:
            workers = 20

        futures = {}
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for d in domains:
                if _stop_event.is_set():
                    break
                futures[ex.submit(_run_one_domain, d.name)] = d

            for fut in as_completed(futures):
                if _stop_event.is_set():
                    break

                d = futures[fut]
                domain_id = getattr(d, "id", None)
                domain_name = getattr(d, "name", None)
                if not domain_id or not domain_name:
                    continue

                result, err = fut.result()

                domain = Domain.query.get(domain_id)
                if not domain:
                    continue

                run = CheckRun(domain_id=domain.id, scheduler_run_id=runlog.id, status="running")
                db.session.add(run)
                db.session.flush()
                run_id = run.id
                db.session.commit()

                try:
                    if result is not None:
                        run.result_json = dumps_result(result)
                        run.status = "ok"
                    else:
                        run.status = "error"
                        run.error = err or "Unknown error"
                finally:
                    run.finished_at = datetime.utcnow()
                    db.session.commit()

                if run_id:
                    _purge_old_runs(domain.id, int(run_id))

                processed += 1
                if run.status == "ok":
                    ok_count += 1
                else:
                    err_count += 1

                runlog.domains_ok = int(ok_count)
                runlog.domains_error = int(err_count)
                try:
                    db.session.commit()
                except Exception:
                    try:
                        db.session.rollback()
                    except Exception:
                        pass

                report_rows.append(
                    {
                        "domain": domain.name,
                        "domain_id": domain.id,
                        "run_id": int(run_id) if run_id else None,
                        "status": run.status,
                        "error": run.error,
                        "summary": (result or {}).get("summary") if result else {},
                    }
                )

        runlog.status = "ok"
    except Exception as e:
        runlog.status = "error"
        runlog.error = str(e)
        try:
            db.session.rollback()
        except Exception:
            pass
    finally:
        if not runlog.domains_total:
            runlog.domains_total = int(processed)
        runlog.domains_ok = int(ok_count)
        runlog.domains_error = int(err_count)
        runlog.finished_at = datetime.utcnow()
        try:
            runlog.report_json = json.dumps({"rows": report_rows}, sort_keys=True)
        except Exception:
            runlog.report_json = None
        try:
            db.session.commit()
        except Exception:
            try:
                db.session.rollback()
            except Exception:
                pass


def _loop(app: Flask) -> None:
    next_run_at: datetime | None = None
    last_enabled = False

    while not _stop_event.is_set():
        with app.app_context():
            settings = _get_settings()
            enabled = bool(settings and settings.schedule_enabled)

            if not enabled:
                next_run_at = None
                last_enabled = False
                _sleep_seconds(30)
                continue

            interval_minutes = int((settings.schedule_interval_minutes if settings else None) or 60)
            if interval_minutes < 5:
                interval_minutes = 5

            now = datetime.utcnow()

            # On startup (or when schedule becomes enabled), schedule the *first* run
            # one full interval in the future. Enabling schedule in the admin UI
            # already triggers an immediate run via trigger_manual_cycle().
            if (not last_enabled) or next_run_at is None:
                next_run_at = now + timedelta(minutes=interval_minutes)
            last_enabled = True

            remaining = (next_run_at - now).total_seconds()
            if remaining > 0:
                _sleep_seconds(int(min(30, remaining)))
                continue

            if _cycle_lock.acquire(blocking=False):
                try:
                    _run_cycle(app, source="scheduled")
                finally:
                    try:
                        _cycle_lock.release()
                    except Exception:
                        pass
            next_run_at = datetime.utcnow() + timedelta(minutes=interval_minutes)

        _sleep_seconds(1)


def start_scheduler(app: Flask) -> None:
    global _thread
    if _thread and _thread.is_alive():
        return

    _stop_event.clear()
    _thread = threading.Thread(target=_loop, args=(app,), daemon=True, name="domaincheck-scheduler")
    _thread.start()


def stop_scheduler() -> None:
    _stop_event.set()
    t = _thread
    if not t:
        return
    try:
        t.join(timeout=5)
    except Exception:
        pass
