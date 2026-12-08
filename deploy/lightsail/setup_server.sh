#!/usr/bin/env bash
# First-time provisioning script for AWS Lightsail ($7/mo Ubuntu 24.04 LTS - 1 GB RAM / 2 vCPU)
# Run as root or via: sudo bash deploy/lightsail/setup_server.sh

set -euo pipefail

APP_USER="prcsurgical"
BASE_DIR="/var/www/prcsurgical"
APP_DIR="${BASE_DIR}/app"
VENV_DIR="${BASE_DIR}/venv"
ENV_DIR="/etc/prcsurgical"
ENV_FILE="${ENV_DIR}/prcsurgical.env"
REPO_URL="${REPO_URL:-https://github.com/Jayhind-Yadav592/prakash.git}"
BRANCH="${BRANCH:-main}"

if [ "$(id -u)" -ne 0 ]; then
    echo "ERROR: Run this setup script with sudo / as root."
    exit 1
fi

echo "[1/8] Checking 1 GB swap safety file..."
if ! swapon --show | grep -q '/swapfile'; then
    fallocate -l 1G /swapfile
    chmod 600 /swapfile
    mkswap /swapfile
    swapon /swapfile
    echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

echo "[2/8] Installing system dependencies (Python, Nginx, PostgreSQL client, UFW, Fail2Ban, Certbot)..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y --no-install-recommends \
    python3 python3-venv python3-pip python3-dev \
    build-essential libpq-dev nginx git curl \
    ufw fail2ban certbot python3-certbot-nginx

echo "[3/8] Configuring UFW firewall (22, 80, 443) and Fail2Ban..."
ufw allow OpenSSH
ufw allow 'Nginx Full'
ufw --force enable
systemctl enable fail2ban
systemctl restart fail2ban

echo "[4/8] Creating unprivileged service user '${APP_USER}' and directories..."
if ! id -u "${APP_USER}" >/dev/null 2>&1; then
    useradd --system --create-home --shell /bin/bash --groups www-data "${APP_USER}"
fi
mkdir -p "${BASE_DIR}" "${ENV_DIR}"
chown -R "${APP_USER}:www-data" "${BASE_DIR}"
chmod 750 "${ENV_DIR}"

echo "[5/8] Fetching repository from ${REPO_URL} (${BRANCH})..."
if [ ! -d "${APP_DIR}/.git" ]; then
    git clone --branch "${BRANCH}" --single-branch "${REPO_URL}" "${APP_DIR}"
else
    git -C "${APP_DIR}" fetch origin "${BRANCH}"
    git -C "${APP_DIR}" checkout "${BRANCH}"
    git -C "${APP_DIR}" pull --ff-only origin "${BRANCH}"
fi
mkdir -p "${APP_DIR}/logs" "${APP_DIR}/media"
chown -R "${APP_USER}:www-data" "${APP_DIR}"

echo "[6/8] Creating virtualenv & installing Python dependencies..."
if [ ! -d "${VENV_DIR}" ]; then
    python3 -m venv "${VENV_DIR}"
fi
"${VENV_DIR}/bin/pip" install --upgrade pip
"${VENV_DIR}/bin/pip" install --no-cache-dir -r "${APP_DIR}/requirements.txt"
chown -R "${APP_USER}:www-data" "${VENV_DIR}"

echo "[7/8] Preparing secure environment file (${ENV_FILE})..."
if [ ! -f "${ENV_FILE}" ]; then
    cp "${APP_DIR}/deploy/lightsail/lightsail.env.example" "${ENV_FILE}"
    GEN_KEY="$("${VENV_DIR}/bin/python" -c 'import secrets; print(secrets.token_urlsafe(64))')"
    sed -i "s|^SECRET_KEY=.*|SECRET_KEY=${GEN_KEY}|" "${ENV_FILE}"
    chown root:www-data "${ENV_FILE}"
    chmod 640 "${ENV_FILE}"
    echo "================================================================="
    echo "ACTION REQUIRED: Edit ${ENV_FILE} and fill DATABASE_URL, ALLOWED_HOSTS, SITE_BASE_URL:"
    echo "  sudo nano ${ENV_FILE}"
    echo "Then re-run: sudo bash ${APP_DIR}/deploy/lightsail/deploy.sh"
    echo "================================================================="
fi

echo "[8/8] Installing systemd & Nginx configs..."
cp "${APP_DIR}/deploy/lightsail/prcsurgical.service" /etc/systemd/system/prcsurgical.service
cp "${APP_DIR}/deploy/lightsail/nginx-prcsurgical.conf" /etc/nginx/sites-available/prcsurgical
ln -sf /etc/nginx/sites-available/prcsurgical /etc/nginx/sites-enabled/prcsurgical
rm -f /etc/nginx/sites-enabled/default

# Allow prcsurgical user passwordless systemctl reload/restart ONLY for prcsurgical service (CI/CD least-privilege)
cat > /etc/sudoers.d/prcsurgical-deploy <<'EOF'
prcsurgical ALL=(root) NOPASSWD: /bin/systemctl restart prcsurgical, /bin/systemctl reload prcsurgical, /bin/systemctl status prcsurgical, /usr/sbin/nginx -t, /bin/systemctl reload nginx
EOF
chmod 440 /etc/sudoers.d/prcsurgical-deploy

systemctl daemon-reload
systemctl enable prcsurgical
nginx -t
systemctl enable nginx
systemctl restart nginx

if grep -q '^DATABASE_URL=postgresql://<' "${ENV_FILE}"; then
    echo "Setup paused before migrate: set your real Neon DATABASE_URL in ${ENV_FILE}, then run deploy.sh."
else
    bash "${APP_DIR}/deploy/lightsail/deploy.sh"
fi
