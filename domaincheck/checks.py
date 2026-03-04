from __future__ import annotations

import json
import os
import socket
from datetime import datetime
import ssl
import time
import urllib.parse
import urllib.request

try:
    import dns.resolver  # type: ignore
except ModuleNotFoundError:
    dns = None


DEFAULT_RBLS = [
    "zen.spamhaus.org",
    "sbl.spamhaus.org",
    "xbl.spamhaus.org",
    "pbl.spamhaus.org",
    "bl.spamcop.net",
    "b.barracudacentral.org",
    "cbl.abuseat.org",
    "rbl.0spam.org",
    "dnsbl.sorbs.net",
    "spam.dnsbl.sorbs.net",
    "dul.dnsbl.sorbs.net",
    "ips.backscatterer.org",
    "psbl.surriel.com",
    "rbl.interserver.net",
    "hostkarma.junkemailfilter.com",
    "truncate.gbudb.net",
    "bl.blocklist.de",
    "dnsbl.dronebl.org",
    "dnsbl.justspam.org",
    "bl.spamrats.com",
    "spam.spamrats.com",
    "noptr.spamrats.com",
    "dyna.spamrats.com",
    "z.mailspike.net",
    "bl.mailspike.net",
]


DEFAULT_DOMAINBLS = [
    "dbl.spamhaus.org",
    "dbl.0spam.org",
    "multi.surbl.org",
    "rhsbl.sorbs.net",
    "uribl.spameatingmonkey.net",
]


def _parse_spf_all(spf_records: list[str]) -> str | None:
    if not spf_records:
        return None
    v = spf_records[0].strip().lower()
    if " -all" in v or v.endswith("-all"):
        return "hardfail"
    if " ~all" in v or v.endswith("~all"):
        return "softfail"
    if " ?all" in v or v.endswith("?all"):
        return "neutral"
    if " +all" in v or v.endswith("+all"):
        return "allowall"
    if " all" in v or v.endswith("all"):
        return "all"
    return None


def _parse_dmarc_policy(dmarc_records: list[str]) -> tuple[str | None, int | None]:
    if not dmarc_records:
        return None, None
    v = dmarc_records[0].strip()
    parts = [p.strip() for p in v.split(";") if p.strip()]
    tags = {}
    for p in parts:
        if "=" not in p:
            continue
        k, val = p.split("=", 1)
        tags[k.strip().lower()] = val.strip()
    policy = tags.get("p")
    pct = None
    if tags.get("pct") and tags.get("pct").isdigit():
        try:
            pct = int(tags.get("pct"))
        except Exception:
            pct = None
    return policy, pct


def _parse_cert_der(der: bytes) -> tuple[datetime | None, str | None]:
    try:
        from cryptography import x509  # type: ignore
        from cryptography.hazmat.backends import default_backend  # type: ignore

        cert = x509.load_der_x509_certificate(der, default_backend())
        expires_at = getattr(cert, "not_valid_after_utc", None)
        if expires_at is None:
            expires_at = cert.not_valid_after
        if getattr(expires_at, "tzinfo", None) is not None:
            expires_at = expires_at.replace(tzinfo=None)
        return expires_at, None
    except Exception as e:
        return None, str(e)


def _smtp_read_response(fp) -> tuple[int | None, list[str]]:
    lines: list[str] = []
    code: int | None = None
    while True:
        raw = fp.readline(4096)
        if not raw:
            break
        try:
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        except Exception:
            line = str(raw)
        lines.append(line)
        if len(line) >= 4 and line[:3].isdigit():
            code = int(line[:3])
            if line[3] == " ":
                break
        if len(lines) >= 50:
            break
    return code, lines


def _smtp_send(fp, s: str) -> None:
    fp.write((s + "\r\n").encode("utf-8"))
    fp.flush()

def _tls_certificate_check(domain: str, timeout_seconds: float = 5.0) -> dict:
    verify_ok = False
    verify_error: str | None = None
    try:
        try:
            context = ssl.create_default_context()
            with socket.create_connection((domain, 443), timeout=timeout_seconds) as sock:
                with context.wrap_socket(sock, server_hostname=domain):
                    verify_ok = True
        except Exception as e:
            verify_ok = False
            verify_error = str(e)

        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        with socket.create_connection((domain, 443), timeout=timeout_seconds) as sock:
            with context.wrap_socket(sock, server_hostname=domain) as ssock:
                der = ssock.getpeercert(binary_form=True)
                cert_dict = ssock.getpeercert() or {}

        if not der:
            return {
                "supported": False,
                "ok": False,
                "error": "Unable to retrieve certificate",
                "verify_ok": verify_ok,
                "verify_error": verify_error,
            }

        expires_at = None
        san: list[str] = []
        subject = None
        issuer = None
        parse_error: str | None = None

        try:
            from cryptography import x509  # type: ignore
            from cryptography.hazmat.backends import default_backend  # type: ignore
            from cryptography.x509.oid import ExtensionOID  # type: ignore

            cert = x509.load_der_x509_certificate(der, default_backend())
            expires_at = getattr(cert, "not_valid_after_utc", None)
            if expires_at is None:
                expires_at = cert.not_valid_after
            if getattr(expires_at, "tzinfo", None) is not None:
                expires_at = expires_at.replace(tzinfo=None)
            try:
                ext = cert.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_ALTERNATIVE_NAME)
                san = list(ext.value.get_values_for_type(x509.DNSName))
            except Exception:
                san = []

            subject = cert.subject.rfc4514_string()
            issuer = cert.issuer.rfc4514_string()
        except ModuleNotFoundError:
            parse_error = "cryptography is not installed"
        except Exception as e:
            parse_error = str(e)

        if expires_at is None:
            try:
                not_after = cert_dict.get("notAfter")
                if not_after:
                    expires_at = datetime.strptime(not_after, "%b %d %H:%M:%S %Y %Z")
                if not san:
                    san = [v for t, v in (cert_dict.get("subjectAltName") or []) if t == "DNS"]
                if subject is None:
                    subject = cert_dict.get("subject")
                if issuer is None:
                    issuer = cert_dict.get("issuer")
            except Exception:
                pass

        if expires_at is None:
            return {
                "supported": True,
                "ok": False,
                "error": parse_error or "Unable to parse certificate",
                "verify_ok": verify_ok,
                "verify_error": verify_error,
            }

        now = datetime.utcnow()
        days_remaining = int((expires_at - now).total_seconds() // 86400)
        return {
            "supported": True,
            "ok": days_remaining >= 0,
            "expires_at": expires_at.replace(tzinfo=None).isoformat() + "Z",
            "days_remaining": days_remaining,
            "issuer": issuer,
            "subject": subject,
            "san": san,
            "verify_ok": verify_ok,
            "verify_error": verify_error,
        }
    except Exception as e:
        return {
            "supported": False,
            "ok": False,
            "error": str(e),
            "verify_ok": verify_ok,
            "verify_error": verify_error,
        }


def _resolve_txt(name: str) -> list[str]:
    if dns is None:
        return []
    qname = _idna_name(name)
    if not qname:
        return []

    for tcp in (False, True):
        try:
            answers = _resolver().resolve(qname, "TXT", tcp=tcp)
            break
        except Exception:
            answers = None
    else:
        answers = None

    if answers is None:
        ns = _env_nameservers()
        if ns:
            r = _resolver(nameservers=ns)
            for tcp in (False, True):
                try:
                    answers = r.resolve(qname, "TXT", tcp=tcp)
                    break
                except Exception:
                    answers = None

    if answers is None:
        return []

    out: list[str] = []
    for rdata in answers:
        parts = []
        for s in getattr(rdata, "strings", []):
            try:
                parts.append(s.decode("utf-8", errors="replace"))
            except Exception:
                parts.append(str(s))
        if not parts:
            try:
                parts = [p.decode("utf-8", errors="replace") for p in rdata.strings]
            except Exception:
                parts = [str(rdata)]
        out.append("".join(parts))
    return out


def _resolve_records(name: str, rtype: str) -> list[str]:
    if dns is None:
        return []

    qname = _idna_name(name)
    if not qname:
        return []

    for tcp in (False, True):
        try:
            answers = _resolver().resolve(qname, rtype, tcp=tcp)
            break
        except Exception:
            answers = None
    else:
        answers = None

    if answers is None:
        ns = _env_nameservers()
        if ns:
            r = _resolver(nameservers=ns)
            for tcp in (False, True):
                try:
                    answers = r.resolve(qname, rtype, tcp=tcp)
                    break
                except Exception:
                    answers = None

    if answers is None:
        return []

    out: list[str] = []
    for rdata in answers:
        out.append(str(rdata).strip())
    return out


def _resolve_ips(hostname: str) -> list[str]:
    ips: set[str] = set()
    for rtype in ("A", "AAAA"):
        for v in _resolve_records(hostname, rtype):
            ips.add(v)
    return sorted(ips)


def _resolve_cname_chain(name: str, max_hops: int = 10) -> list[str]:
    if dns is None:
        return []
    chain: list[str] = []
    current = (name or "").strip().rstrip(".")
    seen: set[str] = set()
    for _ in range(max_hops):
        if not current or current in seen:
            break
        seen.add(current)
        answers = _resolve_records(current, "CNAME")
        if not answers:
            break
        target = (answers[0] or "").strip().rstrip(".")
        if not target:
            break
        chain.append(target)
        current = target
    return chain


def _resolve_ptr(ip: str) -> list[str]:
    if dns is None:
        return []
    try:
        from dns import reversename  # type: ignore

        qname = reversename.from_address(ip)
        out = _resolve_records(str(qname), "PTR")
        return sorted({v.strip().rstrip(".") for v in out if (v or "").strip()})
    except Exception:
        return []


def _env_nameservers() -> list[str] | None:
    raw = (os.environ.get("DOMAINCHECK_DNS_NAMESERVERS") or "").strip()
    if not raw:
        return None
    vals = [v.strip() for v in raw.split(",") if v.strip()]
    return vals or None


def _resolver(*, nameservers: list[str] | None = None):
    r = dns.resolver.Resolver(configure=True)
    r.timeout = 2.0
    r.lifetime = 4.0
    if nameservers:
        r.nameservers = nameservers
    return r


def _idna_name(name: str) -> str:
    v = (name or "").strip().rstrip(".")
    if not v:
        return ""
    try:
        return v.encode("idna").decode("ascii")
    except Exception:
        return v


def _reverse_ipv4(ip: str) -> str | None:
    parts = ip.split(".")
    if len(parts) != 4:
        return None
    if not all(p.isdigit() and 0 <= int(p) <= 255 for p in parts):
        return None
    return ".".join(reversed(parts))


def _rdap_registrar(domain: str, timeout_seconds: float = 4.0) -> dict:
    domain = (domain or "").strip().lower().rstrip(".")
    if not domain:
        return {"supported": False}
    try:
        url = f"https://rdap.org/domain/{urllib.parse.quote(domain)}"
        req = urllib.request.Request(url, headers={"Accept": "application/rdap+json"})
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
            raw = resp.read()
        data = json.loads(raw.decode("utf-8", errors="replace"))

        registrar = None
        registrar_handle = None
        for ent in data.get("entities", []) or []:
            roles = [str(r).lower() for r in (ent.get("roles") or [])]
            if "registrar" not in roles:
                continue
            registrar_handle = ent.get("handle") or registrar_handle
            vcard = ent.get("vcardArray")
            if isinstance(vcard, list) and len(vcard) >= 2 and isinstance(vcard[1], list):
                for item in vcard[1]:
                    if not (isinstance(item, list) and len(item) >= 4):
                        continue
                    key = str(item[0]).lower()
                    if key in ("fn", "org"):
                        registrar = item[3]
                        break
            if registrar:
                break

        status = data.get("status")
        if isinstance(status, list):
            status = [str(s) for s in status]

        return {
            "supported": True,
            "rdap_url": url,
            "registrar": registrar,
            "registrar_handle": registrar_handle,
            "status": status,
        }
    except Exception as e:
        return {"supported": False, "error": str(e)}


def _detect_provider_from_nameservers(ns: list[str]) -> tuple[str | None, list[str]]:
    vals = [str(n).strip().lower().rstrip(".") for n in (ns or []) if str(n).strip()]
    signals: list[str] = []

    def has(substr: str) -> bool:
        return any(substr in n for n in vals)

    if any(n.endswith(".cloudflare.com") for n in vals) or has("cloudflare"):
        signals.append("ns:cloudflare")
        return "Cloudflare", signals
    if any(n.endswith(".awsdns-") for n in vals) or has("awsdns") or has("route53"):
        signals.append("ns:route53")
        return "AWS Route 53", signals
    if has("azure-dns") or has("windows.net"):
        signals.append("ns:azure")
        return "Azure DNS", signals
    if has("dns.google") or has("google"):
        signals.append("ns:google")
        return "Google", signals
    if has("bunny"):
        signals.append("ns:bunny")
        return "Bunny", signals
    return None, signals


def _detect_hosting_from_cname_chain(cname_chain: list[str]) -> tuple[str | None, list[str]]:
    vals = [str(c).strip().lower().rstrip(".") for c in (cname_chain or []) if str(c).strip()]
    if not vals:
        return None, []
    last = vals[-1]
    signals = [f"cname:{last}"]

    if last.endswith(".b-cdn.net") or "b-cdn.net" in last or "bunny" in last:
        return "Bunny", signals
    if "cloudflare" in last or last.endswith(".cdn.cloudflare.net"):
        return "Cloudflare", signals
    if last.endswith(".fastly.net") or "fastly" in last:
        return "Fastly", signals
    if "akamai" in last or last.endswith(".akamai.net"):
        return "Akamai", signals
    if last.endswith(".cloudfront.net") or "cloudfront" in last:
        return "AWS CloudFront", signals
    if last.endswith(".azureedge.net") or "azureedge" in last:
        return "Azure CDN", signals
    if last.endswith(".netlify.app") or "netlify" in last:
        return "Netlify", signals
    if last.endswith(".vercel.app") or "vercel" in last:
        return "Vercel", signals
    return None, signals


def _dnsbl_listings_for_ip(ip: str, rbl_zones: list[str]) -> dict:
    if dns is None:
        return {"ip": ip, "supported": False, "zones": []}
    reversed_v4 = _reverse_ipv4(ip)
    if not reversed_v4:
        return {"ip": ip, "supported": False, "zones": []}

    zones: list[dict] = []
    for zone in rbl_zones:
        qname = f"{reversed_v4}.{zone}"
        listed = False
        answers: list[str] = []
        ttl = None
        txt: list[str] = []
        response_time_ms = None
        try:
            t0 = time.perf_counter()
            a = dns.resolver.resolve(qname, "A")
            response_time_ms = int((time.perf_counter() - t0) * 1000)
            listed = True
            answers = [str(r).strip() for r in a]
            try:
                ttl = getattr(getattr(a, "rrset", None), "ttl", None)
            except Exception:
                ttl = None
            try:
                t = dns.resolver.resolve(qname, "TXT")
                for rdata in t:
                    parts = []
                    for s in getattr(rdata, "strings", []):
                        try:
                            parts.append(s.decode("utf-8", errors="replace"))
                        except Exception:
                            parts.append(str(s))
                    if not parts:
                        parts = [str(rdata)]
                    txt.append("".join(parts).strip())
                txt = [v for v in txt if v]
            except Exception:
                txt = []
        except Exception:
            listed = False
        zones.append(
            {
                "zone": zone,
                "listed": listed,
                "answers": answers,
                "ttl": ttl,
                "response_time_ms": response_time_ms,
                "txt": txt,
            }
        )

    return {"ip": ip, "supported": True, "zones": zones}


def _domainbl_listings(domain: str, zones: list[str]) -> dict:
    if dns is None:
        return {"domain": domain, "supported": False, "zones": []}

    out: list[dict] = []
    for zone in zones:
        qname = f"{domain}.{zone}"
        listed = False
        answers: list[str] = []
        ttl = None
        txt: list[str] = []
        response_time_ms = None
        try:
            t0 = time.perf_counter()
            a = dns.resolver.resolve(qname, "A")
            response_time_ms = int((time.perf_counter() - t0) * 1000)
            listed = True
            answers = [str(r).strip() for r in a]
            try:
                ttl = getattr(getattr(a, "rrset", None), "ttl", None)
            except Exception:
                ttl = None
            try:
                t = dns.resolver.resolve(qname, "TXT")
                for rdata in t:
                    parts = []
                    for s in getattr(rdata, "strings", []):
                        try:
                            parts.append(s.decode("utf-8", errors="replace"))
                        except Exception:
                            parts.append(str(s))
                    if not parts:
                        parts = [str(rdata)]
                    txt.append("".join(parts).strip())
                txt = [v for v in txt if v]
            except Exception:
                txt = []
        except Exception:
            listed = False
        out.append(
            {
                "zone": zone,
                "listed": listed,
                "answers": answers,
                "ttl": ttl,
                "response_time_ms": response_time_ms,
                "txt": txt,
            }
        )

    return {"domain": domain, "supported": True, "zones": out}


def run_domain_checks(
    domain: str,
    *,
    rbl_zones: list[str] | None = None,
    domainbl_zones: list[str] | None = None,
) -> dict:
    if dns is None:
        raise RuntimeError(
            "dnspython is not installed. Activate your venv and run: pip install -r requirements.txt"
        )
    rbls = rbl_zones or DEFAULT_RBLS
    domainbls = domainbl_zones or DEFAULT_DOMAINBLS

    started_at = datetime.utcnow().isoformat() + "Z"

    cname_chain = _resolve_cname_chain(domain)

    ns = _resolve_records(domain, "NS")
    rdap = _rdap_registrar(domain)
    dns_provider, dns_signals = _detect_provider_from_nameservers(ns)
    hosting_provider, hosting_signals = _detect_hosting_from_cname_chain(cname_chain)

    a_aaaa = _resolve_ips(domain)
    ptr = [{"ip": ip, "ptr": _resolve_ptr(ip)} for ip in a_aaaa]

    mx = _resolve_records(domain, "MX")
    mx_hosts: list[str] = []
    for entry in mx:
        parts = entry.split()
        if len(parts) == 2:
            host = parts[1].strip().rstrip(".")
            try:
                host = host.encode("idna").decode("ascii")
            except Exception:
                pass
            if host:
                mx_hosts.append(host)

    mx_ips: dict[str, list[str]] = {h: _resolve_ips(h) for h in mx_hosts}

    txt = _resolve_txt(domain)
    spf = [t for t in txt if t.lower().startswith("v=spf1")]
    spf_all = _parse_spf_all(spf)

    dmarc_txt = _resolve_txt(f"_dmarc.{domain}")
    dmarc = [t for t in dmarc_txt if t.lower().startswith("v=dmarc1")]
    dmarc_policy, dmarc_pct = _parse_dmarc_policy(dmarc)

    tls = _tls_certificate_check(domain)

    a_dnsbl = [_dnsbl_listings_for_ip(ip, rbls) for ip in a_aaaa]

    domainbl = _domainbl_listings(domain, domainbls)

    mx_dnsbl: list[dict] = []
    for host, ips in mx_ips.items():
        for ip in ips:
            row = _dnsbl_listings_for_ip(ip, rbls)
            row["mx_host"] = host
            mx_dnsbl.append(row)

    finished_at = datetime.utcnow().isoformat() + "Z"

    def any_listed(items: list[dict]) -> bool:
        for item in items:
            if not item.get("supported"):
                continue
            for z in item.get("zones", []):
                if z.get("listed"):
                    return True
        return False

    def listed_zones(items: list[dict]) -> list[str]:
        zones: set[str] = set()
        for item in items:
            if not item.get("supported"):
                continue
            for z in item.get("zones", []):
                if z.get("listed") and z.get("zone"):
                    zones.add(str(z.get("zone")))
        return sorted(zones)

    def listed_domain_zones(items: list[dict]) -> list[str]:
        zones: set[str] = set()
        for z in items:
            if z.get("listed") and z.get("zone"):
                zones.add(str(z.get("zone")))
        return sorted(zones)

    summary = {
        "has_a_or_aaaa": len(a_aaaa) > 0,
        "has_mx": len(mx) > 0,
        "has_spf": len(spf) > 0,
        "has_dmarc": len(dmarc) > 0,
        "spf_all": spf_all,
        "dmarc_policy": dmarc_policy,
        "dmarc_pct": dmarc_pct,
        "a_or_aaaa_listed": any_listed(a_dnsbl),
        "a_or_aaaa_listed_zones": listed_zones(a_dnsbl),
        "mx_listed": any_listed(mx_dnsbl),
        "mx_listed_zones": listed_zones(mx_dnsbl),
        "domain_listed": None,
        "domain_listed_zones": [],
        "tls_supported": bool(tls.get("supported")),
        "tls_verify_ok": bool(tls.get("verify_ok")),
        "tls_ok": bool(tls.get("ok")) and bool(tls.get("verify_ok")),
        "tls_days_remaining": tls.get("days_remaining"),
    }

    if domainbl.get("supported"):
        summary["domain_listed"] = any(z.get("listed") for z in domainbl.get("zones", []))
        summary["domain_listed_zones"] = listed_domain_zones(domainbl.get("zones", []))

    return {
        "domain": domain,
        "started_at": started_at,
        "finished_at": finished_at,
        "summary": summary,
        "registration": rdap,
        "providers": {
            "dns": {"provider": dns_provider, "signals": dns_signals},
            "hosting": {"provider": hosting_provider, "signals": hosting_signals},
        },
        "tls": tls,
        "dns": {
            "a_aaaa": a_aaaa,
            "cname": cname_chain,
            "ns": ns,
            "ptr": ptr,
            "mx": mx,
            "txt": txt,
            "spf": spf,
            "dmarc": dmarc,
        },
        "mailsec": {
            "spf_all": spf_all,
            "dmarc_policy": dmarc_policy,
            "dmarc_pct": dmarc_pct,
        },
        "domainbl": {
            "zones": domainbls,
            "domain": domain,
            "supported": domainbl.get("supported"),
            "results": domainbl.get("zones", []),
        },
        "dnsbl": {
            "rbls": rbls,
            "a_aaaa": a_dnsbl,
            "mx": mx_dnsbl,
        },
    }


def dumps_result(result: dict) -> str:
    return json.dumps(result, sort_keys=True, indent=2)
