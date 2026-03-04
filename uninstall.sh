#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────
# IT Tools — Uninstall Script
# Usage:    sudo bash uninstall.sh
# ─────────────────────────────────────────────────────────────────
set -euo pipefail

APP_NAME="it-tools"
APP_DIR="/opt/it-tools"
APP_USER="it-tools"
SERVICE_NAME="it-tools"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; BLUE='\033[0;34m'; NC='\033[0m'
info()  { echo -e "${BLUE}[INFO]${NC}  $*"; }
ok()    { echo -e "${GREEN}[OK]${NC}    $*"; }
warn()  { echo -e "${YELLOW}[WARN]${NC}  $*"; }

if [[ $EUID -ne 0 ]]; then
    echo -e "${RED}[ERROR]${NC} This script must be run as root (use sudo)."
    exit 1
fi

echo ""
echo -e "${YELLOW}This will completely remove IT Tools from this system.${NC}"
echo -e "${YELLOW}The database at ${APP_DIR}/instance/ will be DELETED.${NC}"
read -rp "Are you sure? (y/N): " confirm
if [[ "${confirm,,}" != "y" ]]; then
    echo "Aborted."
    exit 0
fi

info "Stopping service..."
systemctl stop "${SERVICE_NAME}.service" 2>/dev/null || true
systemctl disable "${SERVICE_NAME}.service" 2>/dev/null || true
rm -f "/etc/systemd/system/${SERVICE_NAME}.service"
systemctl daemon-reload
ok "Service removed."

info "Removing Nginx configuration..."
rm -f "/etc/nginx/sites-enabled/${APP_NAME}"
rm -f "/etc/nginx/sites-available/${APP_NAME}"
nginx -t 2>/dev/null && systemctl reload nginx 2>/dev/null || true
ok "Nginx config removed."

info "Removing application directory..."
rm -rf "$APP_DIR"
ok "Application files removed."

info "Removing system user..."
userdel "$APP_USER" 2>/dev/null || true
ok "User removed."

echo ""
echo -e "${GREEN}IT Tools has been uninstalled.${NC}"
echo ""
