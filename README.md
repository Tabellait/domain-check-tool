# IT Tools

A Flask web application providing IT utilities — domain monitoring, DNS tools, password generation, SSL checks, and more.

---

## Quick Install (Production)

Supported: **Debian/Ubuntu**, **Fedora/RHEL/CentOS/Rocky/AlmaLinux**

### Option A: Copy the folder to the server and run the script

```bash
# On your local machine — copy the project folder to the server
scp -r ./it-tools user@your-server:/tmp/it-tools

# On the server
cd /tmp/it-tools
sudo bash install.sh
```

### Option B: Clone from Git

```bash
git clone https://github.com/your-org/it-tools.git
cd it-tools
sudo bash install.sh
```

### What the install script does

1. Detects your OS (Debian/Ubuntu or RHEL/Fedora family)
2. Installs system dependencies (Python 3, Nginx, gcc, rsync, curl)
3. Creates an `it-tools` system user
4. Copies application files to `/opt/it-tools` (preserves existing `.env` and database)
5. Creates a Python virtual environment and installs pip dependencies
6. Generates `.env` with a random secret key and admin password
7. Installs and enables a systemd service
8. Configures Nginx as a reverse proxy
9. Opens firewall ports (80/443) if UFW or firewalld is present
10. Initializes the database and starts everything
11. Runs a health check to verify the app is responding

After install, access the app at `http://your-server-ip` and log in with the credentials shown in the terminal (also saved in `/opt/it-tools/.env`).

---

## Development Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # Edit as needed
python app.py
```

Open: http://localhost:9444

### First-time admin

Set these in `.env` before the first run (only used when the database is empty):

```
ADMIN_USERNAME=admin
ADMIN_PASSWORD=your-secure-password
```

---

## Configuration Reference

All settings are in `.env` (see `.env.example` for defaults):

| Variable | Default | Description |
|---|---|---|
| `SECRET_KEY` | *(required)* | Session signing key. Generate: `python3 -c "import secrets; print(secrets.token_hex(32))"` |
| `DATABASE_URL` | SQLite | Database URI. Supports SQLite, PostgreSQL |
| `BIND_HOST` | `0.0.0.0` | Gunicorn bind address |
| `BIND_PORT` | `9444` | Gunicorn bind port |
| `GUNICORN_WORKERS` | `3` | Number of worker processes |
| `SECURE_COOKIES` | `false` | Set `true` when behind HTTPS (enables Secure flag + HSTS) |
| `PROXY_COUNT` | `1` | Number of reverse proxies (for `X-Forwarded-For`) |
| `SESSION_LIFETIME_HOURS` | `24` | Session expiry |
| `LOG_LEVEL` | `INFO` | Logging level |
| `DOMAINCHECK_WORKERS` | `4` | Parallel domain check threads |
| `ADMIN_USERNAME` | — | Initial admin username (first run only) |
| `ADMIN_PASSWORD` | — | Initial admin password (first run only) |

---

## Service Management

```bash
# Status
systemctl status it-tools

# Start / Stop / Restart
systemctl start it-tools
systemctl stop it-tools
systemctl restart it-tools

# Logs (follow)
journalctl -u it-tools -f

# Logs (last 100 lines)
journalctl -u it-tools -n 100
```

---

## Nginx

Config location: `/etc/nginx/sites-available/it-tools`

```bash
# Test config
nginx -t

# Reload after changes
systemctl reload nginx
```

### Enable HTTPS with Let's Encrypt

```bash
# Debian/Ubuntu
sudo apt install certbot python3-certbot-nginx
sudo certbot --nginx -d it-tools.example.com

# Fedora/RHEL
sudo dnf install certbot python3-certbot-nginx
sudo certbot --nginx -d it-tools.example.com
```

Then set `SECURE_COOKIES=true` in `/opt/it-tools/.env` and restart:

```bash
sudo systemctl restart it-tools
```

---

## Updating / Upgrading

### Option A: Re-run the install script (recommended)

Copy the new source to the server and run the install script again. It automatically detects the existing installation and runs in **upgrade mode** — preserving your `.env`, database, and credentials while updating application files and Python dependencies.

```bash
cd /path/to/new/source
sudo bash install.sh
```

### Option B: Manual update

```bash
cd /path/to/new/source
sudo rsync -a --exclude='.venv' --exclude='.git' --exclude='__pycache__' \
    --exclude='instance/*.sqlite3' --exclude='*.pyc' --exclude='.env' \
    --exclude='venv' ./ /opt/it-tools/
sudo chown -R it-tools:it-tools /opt/it-tools
sudo -u it-tools /opt/it-tools/venv/bin/pip install -r /opt/it-tools/requirements.txt --quiet
sudo systemctl restart it-tools
```

---

## Uninstall

```bash
sudo bash /opt/it-tools/uninstall.sh
```

---

## Architecture

```
/opt/it-tools/
├── domaincheck/          # Flask application package
│   ├── __init__.py       # App factory (security headers, config)
│   ├── routes.py         # All routes and API endpoints
│   ├── models.py         # SQLAlchemy models
│   ├── scheduler.py      # Background domain check scheduler
│   ├── checks.py         # Domain check logic
│   └── ...
├── templates/            # Jinja2 templates
├── static/               # CSS, JS, images
├── instance/             # SQLite database (runtime data)
├── deploy/               # Systemd + Nginx configs
├── wsgi.py               # Gunicorn entry point
├── gunicorn.conf.py      # Gunicorn configuration
├── install.sh            # Automated install script
├── uninstall.sh          # Automated uninstall script
├── .env                  # Environment configuration (secrets)
└── requirements.txt      # Python dependencies
```

## Security Features

- **Security headers**: `X-Content-Type-Options`, `X-Frame-Options`, `X-XSS-Protection`, `Referrer-Policy`, `Permissions-Policy`, `HSTS` (when HTTPS)
- **Secure cookies**: `HttpOnly`, `SameSite=Lax`, `Secure` (when HTTPS)
- **Session protection**: Strong session protection via Flask-Login
- **Systemd hardening**: `NoNewPrivileges`, `PrivateTmp`, `ProtectSystem=strict`, `ProtectHome`, restricted namespaces
- **Reverse proxy**: ProxyFix middleware for correct IP forwarding
- **CSRF protection**: Flask-WTF CSRF tokens on all forms

## Notes

- DNSBL checks rely on public RBL zones (e.g. Spamhaus) which may rate-limit automated queries.
- The background scheduler runs domain checks on a configurable interval.
- SQLite is suitable for small-to-medium deployments. For high concurrency, use PostgreSQL.
