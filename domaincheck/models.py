from __future__ import annotations

from datetime import datetime

from flask_login import UserMixin

from .db import db


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    is_admin = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    totp_secret = db.Column(db.String(64), nullable=True)
    totp_enforced = db.Column(db.Boolean, nullable=False, default=False)


class DomainTag(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(64), unique=True, nullable=False, index=True)
    color = db.Column(db.String(7), nullable=False, default='#6366f1')


domain_tags = db.Table(
    'domain_tag_assoc',
    db.Column('domain_id', db.Integer, db.ForeignKey('domain.id'), primary_key=True),
    db.Column('tag_id', db.Integer, db.ForeignKey('domain_tag.id'), primary_key=True),
)


class Domain(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(253), unique=True, nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    sort_order = db.Column(db.Integer, nullable=False, default=0)

    last_alert_hash = db.Column(db.String(64), nullable=True)
    last_alert_sent_at = db.Column(db.DateTime, nullable=True)

    tags = db.relationship('DomainTag', secondary=domain_tags, backref=db.backref('domains', lazy=True))


class CheckRun(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    domain_id = db.Column(db.Integer, db.ForeignKey("domain.id"), nullable=False, index=True)
    scheduler_run_id = db.Column(
        db.Integer, db.ForeignKey("scheduler_run.id"), nullable=True, index=True
    )
    started_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    finished_at = db.Column(db.DateTime, nullable=True)

    status = db.Column(db.String(32), nullable=False, default="running")
    result_json = db.Column(db.Text, nullable=True)
    error = db.Column(db.Text, nullable=True)

    domain = db.relationship("Domain", backref=db.backref("check_runs", lazy=True, cascade="all, delete-orphan"))
    scheduler_run = db.relationship("SchedulerRun", backref=db.backref("check_runs", lazy=True))


class AppSettings(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    smtp_host = db.Column(db.String(255), nullable=True)
    smtp_port = db.Column(db.Integer, nullable=True)
    smtp_username = db.Column(db.String(255), nullable=True)
    smtp_password = db.Column(db.String(255), nullable=True)
    smtp_use_starttls = db.Column(db.Boolean, nullable=False, default=True)
    smtp_use_ssl = db.Column(db.Boolean, nullable=False, default=False)
    smtp_from_email = db.Column(db.String(255), nullable=True)
    notify_to_emails = db.Column(db.Text, nullable=True)

    slack_enabled = db.Column(db.Boolean, nullable=False, default=False)
    slack_webhook_url = db.Column(db.String(2000), nullable=True)

    virustotal_api_key = db.Column(db.String(255), nullable=True)

    schedule_enabled = db.Column(db.Boolean, nullable=False, default=False)
    schedule_interval_minutes = db.Column(db.Integer, nullable=False, default=60)


class SchedulerRun(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    source = db.Column(db.String(32), nullable=False, default="scheduled", index=True)
    started_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)
    finished_at = db.Column(db.DateTime, nullable=True)

    status = db.Column(db.String(32), nullable=False, default="running", index=True)
    domains_total = db.Column(db.Integer, nullable=False, default=0)
    domains_ok = db.Column(db.Integer, nullable=False, default=0)
    domains_error = db.Column(db.Integer, nullable=False, default=0)
    error = db.Column(db.Text, nullable=True)

    report_json = db.Column(db.Text, nullable=True)


class QuickCheck(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)

    domain = db.Column(db.String(253), nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)

    status = db.Column(db.String(32), nullable=False, default="ok", index=True)
    result_json = db.Column(db.Text, nullable=True)
    error = db.Column(db.Text, nullable=True)

    user = db.relationship("User", backref=db.backref("quick_checks", lazy=True, cascade="all, delete-orphan"))


class UserFavorite(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    tool_id = db.Column(db.String(64), nullable=False)

    __table_args__ = (db.UniqueConstraint("user_id", "tool_id", name="uq_user_tool"),)

    user = db.relationship("User", backref=db.backref("favorites", lazy=True, cascade="all, delete-orphan"))


class ApiKey(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    name = db.Column(db.String(64), nullable=False)
    key_hash = db.Column(db.String(255), nullable=False)
    prefix = db.Column(db.String(8), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    last_used_at = db.Column(db.DateTime, nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    user = db.relationship('User', backref=db.backref('api_keys', lazy=True, cascade='all, delete-orphan'))


class HealthAlert(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    domain_id = db.Column(db.Integer, db.ForeignKey('domain.id'), nullable=False, index=True)
    old_health = db.Column(db.String(32), nullable=True)
    new_health = db.Column(db.String(32), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)
    acknowledged = db.Column(db.Boolean, nullable=False, default=False)

    domain = db.relationship('Domain', backref=db.backref('health_alerts', lazy=True, cascade='all, delete-orphan'))


class PasswordHistory(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False, index=True)
    password = db.Column(db.Text, nullable=False)
    mode = db.Column(db.String(32), nullable=False, default="password")
    length = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)

    user = db.relationship("User", backref=db.backref("password_history", lazy=True, cascade="all, delete-orphan"))
