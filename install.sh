#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────
# IT Tools — Automated Install / Upgrade Script
# Supports: Debian/Ubuntu, Fedora/RHEL/CentOS/AlmaLinux/Rocky
# Usage:    sudo bash install.sh
#
# Fresh install:  copies app to /opt/it-tools, creates venv,
#                 systemd service, nginx, .env, and starts everything.
# Upgrade:        preserves .env, database, and venv; only updates
#                 application files and pip dependencies.
# ─────────────────────────────────────────────────────────────────
set -euo pipefail

# ── Colors & helpers ──────────────────────────────────────────────
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
BLUE='\033[0;34m'; BOLD='\033[1m'; NC='\033[0m'
info()  { echo -e "${BLUE}[INFO]${NC}  $*"; }
ok()    { echo -e "${GREEN}[ OK ]${NC}  $*"; }
warn()  { echo -e "${YELLOW}[WARN]${NC}  $*"; }
err()   { echo -e "${RED}[ERR ]${NC} $*"; }
step()  { echo -e "\n${BOLD}── $* ──${NC}"; }

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# ── Configuration ─────────────────────────────────────────────────
APP_NAME="it-tools"
APP_DIR="/opt/it-tools"
APP_USER="it-tools"
APP_GROUP="it-tools"
VENV_DIR="${APP_DIR}/venv"
SERVICE_NAME="it-tools"
ENV_FILE="${APP_DIR}/.env"

# ── Pre-flight checks ────────────────────────────────────────────
if [[ $EUID -ne 0 ]]; then
    err "This script must be run as root (use sudo)."
    exit 1
fi

# Verify we're running from the source directory
if [[ ! -f "${SCRIPT_DIR}/wsgi.py" ]] || [[ ! -f "${SCRIPT_DIR}/requirements.txt" ]]; then
    err "Cannot find application files in ${SCRIPT_DIR}."
    err "Run this script from the IT Tools source directory."
    exit 1
fi

# ── Detect fresh install vs upgrade ──────────────────────────────
IS_UPGRADE=false
if [[ -f "$ENV_FILE" ]] && [[ -d "${APP_DIR}/domaincheck" ]]; then
    IS_UPGRADE=true
fi

# ── Banner ────────────────────────────────────────────────────────
echo ""
echo -e "${BLUE}═══════════════════════════════════════════════════════════${NC}"
if $IS_UPGRADE; then
    echo -e "${BLUE}  IT Tools — Upgrade${NC}"
else
    echo -e "${BLUE}  IT Tools — Fresh Install${NC}"
fi
echo -e "${BLUE}═══════════════════════════════════════════════════════════${NC}"
echo ""

# ── Interactive setup (fresh install only) ────────────────────────
if $IS_UPGRADE; then
    info "Existing installation detected at ${APP_DIR}"
    info "Your .env, database, and credentials will be preserved."
    echo ""
    read -rp "$(echo -e "${YELLOW}Proceed with upgrade? [Y/n]:${NC} ")" CONFIRM
    if [[ "${CONFIRM,,}" == "n" ]]; then
        echo "Aborted."
        exit 0
    fi
    # Read existing port from .env for nginx update
    BIND_PORT=$(grep '^BIND_PORT=' "$ENV_FILE" 2>/dev/null | cut -d'=' -f2- || echo "9444")
else
    read -rp "$(echo -e "${YELLOW}Enter application port [9444]:${NC} ")" INPUT_PORT
    BIND_PORT="${INPUT_PORT:-9444}"
    if ! [[ "$BIND_PORT" =~ ^[0-9]+$ ]] || (( BIND_PORT < 1 || BIND_PORT > 65535 )); then
        err "Invalid port: ${BIND_PORT}. Must be 1–65535."
        exit 1
    fi

    read -rp "$(echo -e "${YELLOW}Enter admin username [admin]:${NC} ")" INPUT_ADMIN_USER
    ADMIN_USER="${INPUT_ADMIN_USER:-admin}"

    read -rsp "$(echo -e "${YELLOW}Enter admin password [auto-generate]:${NC} ")" INPUT_ADMIN_PASS
    echo ""
    if [[ -z "$INPUT_ADMIN_PASS" ]]; then
        ADMIN_PASS="$(python3 -c "import secrets; print(secrets.token_urlsafe(16))" 2>/dev/null || openssl rand -base64 18)"
        info "Auto-generated admin password (shown at the end)."
    else
        ADMIN_PASS="$INPUT_ADMIN_PASS"
    fi

    echo ""
    echo -e "  ${BLUE}Port:${NC}           ${BIND_PORT}"
    echo -e "  ${BLUE}Admin user:${NC}     ${ADMIN_USER}"
    echo -e "  ${BLUE}Install dir:${NC}    ${APP_DIR}"
    echo ""
    read -rp "$(echo -e "${YELLOW}Proceed with installation? [Y/n]:${NC} ")" CONFIRM
    if [[ "${CONFIRM,,}" == "n" ]]; then
        echo "Aborted."
        exit 0
    fi
fi
echo ""

# ── Detect OS family ─────────────────────────────────────────────
detect_os() {
    if [[ -f /etc/os-release ]]; then
        . /etc/os-release
        OS_ID="${ID,,}"
        OS_ID_LIKE="${ID_LIKE,,:-}"
    else
        err "Cannot detect OS. /etc/os-release not found."
        exit 1
    fi

    if [[ "$OS_ID" == "debian" || "$OS_ID" == "ubuntu" || "$OS_ID_LIKE" == *"debian"* ]]; then
        PKG_FAMILY="debian"
    elif [[ "$OS_ID" == "fedora" || "$OS_ID" == "rhel" || "$OS_ID" == "centos" || "$OS_ID" == "rocky" || "$OS_ID" == "almalinux" || "$OS_ID_LIKE" == *"rhel"* || "$OS_ID_LIKE" == *"fedora"* ]]; then
        PKG_FAMILY="rhel"
    else
        err "Unsupported OS: ${OS_ID}. Supported: Debian/Ubuntu, Fedora/RHEL/CentOS/Rocky/Alma."
        exit 1
    fi
    ok "Detected OS: ${OS_ID} (${PKG_FAMILY} family)"
}

# ── Install system dependencies ───────────────────────────────────
install_deps() {
    step "Installing system dependencies"
    if [[ "$PKG_FAMILY" == "debian" ]]; then
        apt-get update -qq
        apt-get install -y -qq python3 python3-venv python3-pip python3-dev \
            gcc libffi-dev libssl-dev nginx curl rsync >/dev/null 2>&1
    else
        if command -v dnf &>/dev/null; then
            PKG_MGR="dnf"
        else
            PKG_MGR="yum"
        fi
        $PKG_MGR install -y -q python3 python3-pip python3-devel \
            gcc libffi-devel openssl-devel nginx curl rsync >/dev/null 2>&1
    fi
    ok "System dependencies installed."
}

# ── Create service user ───────────────────────────────────────────
create_user() {
    step "Service user"
    if id "$APP_USER" &>/dev/null; then
        ok "User '${APP_USER}' already exists."
    else
        useradd --system --shell /usr/sbin/nologin --home-dir "$APP_DIR" --create-home "$APP_USER"
        ok "User '${APP_USER}' created."
    fi
}

# ── Deploy application files ─────────────────────────────────────
deploy_app() {
    step "Deploying application files"

    # Stop service during upgrade to avoid file conflicts
    if $IS_UPGRADE && systemctl is-active --quiet "${SERVICE_NAME}.service" 2>/dev/null; then
        info "Stopping service for upgrade..."
        systemctl stop "${SERVICE_NAME}.service"
    fi

    # Create directory structure
    mkdir -p "${APP_DIR}/instance"

    # Copy application files, preserving .env, database, and venv
    if command -v rsync &>/dev/null; then
        rsync -a \
            --exclude='.venv' \
            --exclude='.git' \
            --exclude='__pycache__' \
            --exclude='*.pyc' \
            --exclude='instance/*.sqlite3' \
            --exclude='.env' \
            --exclude='venv' \
            "${SCRIPT_DIR}/" "${APP_DIR}/"
    else
        # Fallback: plain cp (less elegant but works everywhere)
        info "rsync not found, using cp..."
        # Copy everything except protected paths
        find "${SCRIPT_DIR}" -mindepth 1 -maxdepth 1 \
            ! -name '.venv' ! -name '.git' ! -name '__pycache__' \
            ! -name '.env' ! -name 'venv' ! -name 'instance' \
            -exec cp -a {} "${APP_DIR}/" \;
        # Copy instance dir structure but not the database
        mkdir -p "${APP_DIR}/instance"
    fi

    ok "Application files deployed to ${APP_DIR}"
}

# ── Set up Python virtual environment ─────────────────────────────
setup_venv() {
    step "Python virtual environment"
    if [[ ! -d "$VENV_DIR" ]]; then
        info "Creating virtual environment..."
        python3 -m venv "$VENV_DIR"
    fi

    info "Installing/upgrading Python dependencies..."
    "${VENV_DIR}/bin/pip" install --upgrade pip setuptools wheel --quiet 2>&1 | tail -1 || true
    "${VENV_DIR}/bin/pip" install -r "${APP_DIR}/requirements.txt" --quiet 2>&1 | tail -1 || true

    # Verify critical packages
    if ! "${VENV_DIR}/bin/python" -c "import flask; import gunicorn" 2>/dev/null; then
        err "Critical Python packages missing. Check pip output above."
        exit 1
    fi

    ok "Python dependencies installed."
}

# ── Configure environment ─────────────────────────────────────────
configure_env() {
    step "Environment configuration"
    if [[ -f "$ENV_FILE" ]]; then
        ok "Existing .env preserved at ${ENV_FILE}"
        return
    fi

    info "Creating .env configuration..."
    SECRET_KEY=$(python3 -c "import secrets; print(secrets.token_hex(32))" 2>/dev/null || openssl rand -hex 32)

    cat > "$ENV_FILE" <<EOF
# IT Tools — Production Configuration
# Generated on $(date -u +"%Y-%m-%d %H:%M:%S UTC")

SECRET_KEY=${SECRET_KEY}
FLASK_ENV=production

# Initial admin (only used on first run when DB is empty)
ADMIN_USERNAME=${ADMIN_USER}
ADMIN_PASSWORD=${ADMIN_PASS}

# Server
BIND_HOST=0.0.0.0
BIND_PORT=${BIND_PORT}
GUNICORN_WORKERS=3

# Security
SECURE_COOKIES=false
PROXY_COUNT=1
SESSION_LIFETIME_HOURS=24

# Logging
LOG_LEVEL=INFO

# Scheduler
DOMAINCHECK_WORKERS=4
EOF

    chmod 600 "$ENV_FILE"
    ok ".env created at ${ENV_FILE}"
}

# ── Set file permissions ──────────────────────────────────────────
set_permissions() {
    step "File permissions"
    chown -R "${APP_USER}:${APP_GROUP}" "$APP_DIR"
    chmod -R 750 "$APP_DIR"
    chmod 700 "${APP_DIR}/instance"
    if [[ -f "$ENV_FILE" ]]; then
        chmod 600 "$ENV_FILE"
    fi
    ok "Permissions set."
}

# ── Install systemd service ───────────────────────────────────────
install_service() {
    step "Systemd service"
    cp "${APP_DIR}/deploy/it-tools.service" "/etc/systemd/system/${SERVICE_NAME}.service"
    systemctl daemon-reload
    systemctl enable "${SERVICE_NAME}.service" 2>/dev/null
    ok "Systemd service installed and enabled."
}

# ── Configure Nginx ───────────────────────────────────────────────
configure_nginx() {
    step "Nginx reverse proxy"
    NGINX_CONF="/etc/nginx/sites-available/${APP_NAME}"
    NGINX_LINK="/etc/nginx/sites-enabled/${APP_NAME}"

    # Handle RHEL-style nginx (no sites-available)
    if [[ ! -d "/etc/nginx/sites-available" ]]; then
        mkdir -p /etc/nginx/sites-available /etc/nginx/sites-enabled
        if ! grep -q "sites-enabled" /etc/nginx/nginx.conf 2>/dev/null; then
            sed -i '/http {/a \    include /etc/nginx/sites-enabled/*;' /etc/nginx/nginx.conf
        fi
    fi

    cp "${APP_DIR}/deploy/it-tools-nginx.conf" "$NGINX_CONF"

    # Update port in nginx config
    sed -i "s/127.0.0.1:9444/127.0.0.1:${BIND_PORT}/g" "$NGINX_CONF"

    if [[ ! -L "$NGINX_LINK" ]]; then
        ln -sf "$NGINX_CONF" "$NGINX_LINK"
    fi

    # Remove default site if it exists
    if [[ -L "/etc/nginx/sites-enabled/default" ]]; then
        rm -f "/etc/nginx/sites-enabled/default"
    fi

    if nginx -t 2>/dev/null; then
        ok "Nginx configuration valid."
    else
        warn "Nginx configuration test failed. Check: ${NGINX_CONF}"
    fi
}

# ── Configure firewall ────────────────────────────────────────────
configure_firewall() {
    step "Firewall"
    if command -v ufw &>/dev/null; then
        ufw allow 80/tcp >/dev/null 2>&1 || true
        ufw allow 443/tcp >/dev/null 2>&1 || true
        ok "UFW rules added for ports 80 and 443."
    elif command -v firewall-cmd &>/dev/null; then
        firewall-cmd --permanent --add-service=http >/dev/null 2>&1 || true
        firewall-cmd --permanent --add-service=https >/dev/null 2>&1 || true
        firewall-cmd --reload >/dev/null 2>&1 || true
        ok "Firewalld rules added for HTTP/HTTPS."
    else
        ok "No firewall detected — skipping."
    fi
}

# ── Initialize database ──────────────────────────────────────────
init_database() {
    step "Database"
    if [[ -f "${APP_DIR}/instance/domaincheck.sqlite3" ]]; then
        ok "Existing database preserved."
        return
    fi

    info "Initializing new database..."
    cd "$APP_DIR"
    sudo -u "$APP_USER" bash -c "
        set -a
        source '${ENV_FILE}'
        set +a
        '${VENV_DIR}/bin/python' -c 'from domaincheck import create_app; create_app()'
    "
    ok "Database initialized."
}

# ── Start services ────────────────────────────────────────────────
start_services() {
    step "Starting services"
    systemctl restart "${SERVICE_NAME}.service"
    systemctl restart nginx

    sleep 3
    if systemctl is-active --quiet "${SERVICE_NAME}.service"; then
        ok "IT Tools service is running."
    else
        err "Service failed to start!"
        err "Check logs: journalctl -u ${SERVICE_NAME} -n 50"
        return 1
    fi

    if systemctl is-active --quiet nginx; then
        ok "Nginx is running."
    else
        warn "Nginx failed to start. Check: journalctl -u nginx -n 50"
    fi
}

# ── Health check ──────────────────────────────────────────────────
health_check() {
    step "Health check"
    local url="http://127.0.0.1:${BIND_PORT}"
    local status
    status=$(curl -s -o /dev/null -w "%{http_code}" --max-time 5 "$url" 2>/dev/null || echo "000")
    if [[ "$status" == "200" || "$status" == "302" ]]; then
        ok "Application responding (HTTP ${status}) at ${url}"
    else
        warn "Application returned HTTP ${status}. It may still be starting up."
        warn "Check: journalctl -u ${SERVICE_NAME} -n 30"
    fi
}

# ── Print summary ─────────────────────────────────────────────────
print_summary() {
    local SERVER_IP
    SERVER_IP=$(hostname -I 2>/dev/null | awk '{print $1}' || echo 'your-server-ip')

    echo ""
    echo -e "${GREEN}═══════════════════════════════════════════════════════════${NC}"
    if $IS_UPGRADE; then
        echo -e "${GREEN}  IT Tools — Upgrade Complete${NC}"
    else
        echo -e "${GREEN}  IT Tools — Installation Complete${NC}"
    fi
    echo -e "${GREEN}═══════════════════════════════════════════════════════════${NC}"
    echo ""
    echo -e "  ${BLUE}Application:${NC}  ${APP_DIR}"
    echo -e "  ${BLUE}Config:${NC}       ${ENV_FILE}"
    echo -e "  ${BLUE}Database:${NC}     ${APP_DIR}/instance/domaincheck.sqlite3"
    echo -e "  ${BLUE}Service:${NC}      systemctl {start|stop|restart|status} ${SERVICE_NAME}"
    echo -e "  ${BLUE}Logs:${NC}         journalctl -u ${SERVICE_NAME} -f"
    echo -e "  ${BLUE}Nginx:${NC}        /etc/nginx/sites-available/${APP_NAME}"
    echo ""
    echo -e "  ${YELLOW}Access:${NC}       http://${SERVER_IP}"
    echo -e "  ${YELLOW}Direct:${NC}       http://${SERVER_IP}:${BIND_PORT}"
    echo ""

    if ! $IS_UPGRADE; then
        echo -e "  ${YELLOW}Admin credentials are in:${NC} ${ENV_FILE}"
        if [[ -f "$ENV_FILE" ]]; then
            local ADMIN_PW
            ADMIN_PW=$(grep '^ADMIN_PASSWORD=' "$ENV_FILE" 2>/dev/null | cut -d'=' -f2- || true)
            local ADMIN_UN
            ADMIN_UN=$(grep '^ADMIN_USERNAME=' "$ENV_FILE" 2>/dev/null | cut -d'=' -f2- || true)
            if [[ -n "$ADMIN_PW" ]]; then
                echo -e "  ${RED}Admin user:${NC}     ${ADMIN_UN}"
                echo -e "  ${RED}Admin password:${NC} ${ADMIN_PW}"
                echo ""
                echo -e "  ${YELLOW}⚠  Save these credentials! Change the password after first login.${NC}"
            fi
        fi
        echo ""
    fi

    echo -e "  ${BLUE}Useful commands:${NC}"
    echo "    systemctl status ${SERVICE_NAME}        # Check service status"
    echo "    journalctl -u ${SERVICE_NAME} -f        # Follow logs"
    echo "    systemctl restart ${SERVICE_NAME}        # Restart after config changes"
    echo "    nginx -t && systemctl reload nginx      # Reload Nginx"
    echo "    sudo bash ${APP_DIR}/uninstall.sh       # Uninstall"
    echo ""
}

# ── Main ──────────────────────────────────────────────────────────
main() {
    detect_os
    install_deps
    create_user
    deploy_app
    setup_venv
    configure_env
    set_permissions
    install_service
    configure_nginx
    configure_firewall
    init_database
    start_services
    health_check
    print_summary
}

main "$@"
