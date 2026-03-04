from __future__ import annotations

import hashlib
import smtplib
import json
import urllib.request
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Iterable


@dataclass
class IssueReport:
    ok: bool
    lines: list[str]
    digest: str


def _bool_icon(value: bool) -> str:
    return "OK" if value else "FAIL"


def _format_days(days: int | None) -> str:
    if days is None:
        return "—"
    return str(days)


def evaluate_issues(result: dict | None, status: str) -> IssueReport:
    lines: list[str] = []
    if status != "ok":
        lines.append(f"Run status: {status}")

    summary = (result or {}).get("summary") or {}

    if summary.get("has_mx") is False:
        lines.append("Missing MX records")
    if summary.get("has_spf") is False:
        lines.append("Missing SPF")
    if summary.get("has_dmarc") is False:
        lines.append("Missing DMARC")
    if summary.get("a_or_aaaa_listed") is True:
        zones = summary.get("a_or_aaaa_listed_zones") or []
        if zones:
            lines.append("A/AAAA listed in DNSBL: " + ", ".join(zones))
        else:
            lines.append("A/AAAA listed in DNSBL")
    if summary.get("mx_listed") is True:
        zones = summary.get("mx_listed_zones") or []
        if zones:
            lines.append("MX listed in DNSBL: " + ", ".join(zones))
        else:
            lines.append("MX listed in DNSBL")
    if summary.get("domain_listed") is True:
        zones = summary.get("domain_listed_zones") or []
        if zones:
            lines.append("Domain listed in reputation database: " + ", ".join(zones))
        else:
            lines.append("Domain listed in reputation database")

    spf_all = summary.get("spf_all")
    if spf_all == "allowall":
        lines.append("SPF is allow-all (+all)")

    dmarc_policy = (summary.get("dmarc_policy") or "").lower()
    dmarc_pct = summary.get("dmarc_pct")
    if dmarc_policy == "none":
        lines.append("DMARC policy is p=none")
    if dmarc_policy in ("reject", "quarantine") and isinstance(dmarc_pct, int) and dmarc_pct < 100:
        lines.append(f"DMARC enforcement is partial (pct={dmarc_pct})")

    tls_supported = summary.get("tls_supported")
    tls_ok = summary.get("tls_ok")
    tls_days = summary.get("tls_days_remaining")
    if tls_supported is False:
        lines.append("TLS certificate check unavailable")
    elif tls_ok is False:
        lines.append("TLS certificate invalid/expired")
    elif isinstance(tls_days, int) and tls_days <= 30:
        lines.append(f"TLS certificate expiring soon ({tls_days} days)")

    ok = len(lines) == 0
    raw = "\n".join(lines)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return IssueReport(ok=ok, lines=lines, digest=digest)


def _split_emails(to_emails: str | None) -> list[str]:
    if not to_emails:
        return []
    out: list[str] = []
    for part in to_emails.split(","):
        v = part.strip()
        if v:
            out.append(v)
    return out


def build_email(
    *,
    app_name: str,
    domain: str,
    issues: IssueReport,
    result: dict | None,
    status: str,
) -> EmailMessage:
    summary = (result or {}).get("summary") or {}
    tls = (result or {}).get("tls") or {}

    subject = f"[{app_name}] Issues detected for {domain}" if not issues.ok else f"[{app_name}] OK: {domain}"

    msg = EmailMessage()
    msg["Subject"] = subject

    lines = []
    lines.append(f"Domain: {domain}")
    lines.append(f"Status: {status}")
    if issues.lines:
        lines.append("\nIssues:")
        for l in issues.lines:
            lines.append(f"- {l}")

    tls_expires = tls.get("expires_at")
    if tls_expires:
        lines.append("\nTLS:")
        lines.append(f"- Expires: {tls_expires}")
        lines.append(f"- Days remaining: {_format_days(summary.get('tls_days_remaining'))}")

    plain = "\n".join(lines)

    def badge(text: str, ok: bool) -> str:
        bg = "#198754" if ok else "#dc3545"
        return f"<span style=\"display:inline-block;padding:2px 8px;border-radius:999px;background:{bg};color:#fff;font-weight:600;font-size:12px;\">{text}</span>"

    def row(label: str, value_html: str) -> str:
        return (
            "<tr>"
            f"<td style=\"padding:8px 10px;border-bottom:1px solid #2b2f36;color:#b8c0cc;\">{label}</td>"
            f"<td style=\"padding:8px 10px;border-bottom:1px solid #2b2f36;color:#e8edf3;\">{value_html}</td>"
            "</tr>"
        )

    html_issues = ""
    if issues.lines:
        items = "".join(
            f"<li style=\"margin:0 0 6px 0;\">{l}</li>" for l in issues.lines
        )
        html_issues = f"<div style=\"margin-top:14px;\"><div style=\"font-weight:700;margin-bottom:6px;\">Issues</div><ul style=\"margin:0;padding-left:18px;\">{items}</ul></div>"

    html = f"""
<!doctype html>
<html>
  <body style="margin:0;background:#0b0f14;color:#e8edf3;font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,Helvetica,Arial,sans-serif;">
    <div style="max-width:720px;margin:0 auto;padding:24px;">
      <div style="font-size:18px;font-weight:800;margin-bottom:10px;">{app_name}</div>
      <div style="background:#151a21;border:1px solid #2b2f36;border-radius:12px;padding:16px;">
        <div style="display:flex;justify-content:space-between;gap:12px;align-items:flex-start;">
          <div>
            <div style="font-size:16px;font-weight:800;margin-bottom:2px;">{domain}</div>
            <div style="color:#b8c0cc;font-size:13px;">Automated scheduled check</div>
          </div>
          <div>{badge('OK' if issues.ok else 'Needs attention', issues.ok)}</div>
        </div>

        <table style="width:100%;border-collapse:collapse;margin-top:12px;">
          {row('Run status', status)}
          {row('MX', badge(_bool_icon(bool(summary.get('has_mx'))), bool(summary.get('has_mx'))))}
          {row('SPF', badge(_bool_icon(bool(summary.get('has_spf'))), bool(summary.get('has_spf'))))}
          {row('SPF policy', (summary.get('spf_all') or '—'))}
          {row('DMARC', badge(_bool_icon(bool(summary.get('has_dmarc'))), bool(summary.get('has_dmarc'))))}
          {row('DMARC policy', (summary.get('dmarc_policy') or '—'))}
          {row('Domain reputation', badge('CLEAN' if not summary.get('domain_listed') else 'LISTED', not summary.get('domain_listed')))}
          {row('A/AAAA DNSBL', badge('CLEAN' if not summary.get('a_or_aaaa_listed') else 'LISTED', not summary.get('a_or_aaaa_listed')))}
          {row('MX DNSBL', badge('CLEAN' if not summary.get('mx_listed') else 'LISTED', not summary.get('mx_listed')))}
          {row('TLS days remaining', _format_days(summary.get('tls_days_remaining')))}
          {row('TLS expires', (tls.get('expires_at') or '—'))}
        </table>

        {html_issues}
      </div>

      <div style="color:#7f8997;font-size:12px;margin-top:12px;">
        This message was generated by {app_name}. You can adjust scheduling and recipients in Settings.
      </div>
    </div>
  </body>
</html>
""".strip()

    msg.set_content(plain)
    msg.add_alternative(html, subtype="html")
    return msg


def send_email(
    *,
    smtp_host: str,
    smtp_port: int,
    smtp_username: str | None,
    smtp_password: str | None,
    smtp_use_starttls: bool,
    smtp_use_ssl: bool,
    from_email: str,
    to_emails: Iterable[str],
    message: EmailMessage,
) -> None:
    to_list = list(to_emails)
    if not to_list:
        raise RuntimeError("No recipient emails configured")

    message["From"] = from_email
    message["To"] = ", ".join(to_list)

    if smtp_use_ssl:
        server: smtplib.SMTP = smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=15)
    else:
        server = smtplib.SMTP(smtp_host, smtp_port, timeout=15)

    try:
        server.ehlo()
        if smtp_use_starttls and not smtp_use_ssl:
            server.starttls()
            server.ehlo()
        if smtp_username and smtp_password:
            server.login(smtp_username, smtp_password)
        server.send_message(message)
    finally:
        try:
            server.quit()
        except Exception:
            pass


def parse_recipients(to_emails: str | None) -> list[str]:
    return _split_emails(to_emails)


def send_slack_webhook(*, webhook_url: str, text: str) -> None:
    body = json.dumps({"text": text}).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        resp.read()
