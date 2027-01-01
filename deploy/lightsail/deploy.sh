#!/usr/bin/env bash
# Idempotent zero-secret deployment script for AWS Lightsail

set -euo pipefail

APP_DIR="/var/www/prcsurgical/app"
VENV_DIR="/var/www/prcsurgical/venv"
ENV_FILE="/etc/prcsurgical/prcsurgical.env"
BRANCH="${BRANCH:-main}"

if [ ! -f "${ENV_FILE}" ]; then
    echo "ERROR: ${ENV_FILE} not found."
    exit 1
fi

set -a
# shellcheck disable=SC1090
source "${ENV_FILE}"
set +a

echo "[1/5] Pulling latest code from Git (${BRANCH})..."
cd "${APP_DIR}"
git fetch origin "${BRANCH}"
git reset --hard "origin/${BRANCH}"

echo "[2/5] Installing/updating Python packages..."
"${VENV_DIR}/bin/pip" install --no-cache-dir -r "${APP_DIR}/requirements.txt"

echo "[3/5] Running Django deployment check, collectstatic & migrations..."
"${VENV_DIR}/bin/python" manage.py check --deploy
"${VENV_DIR}/bin/python" manage.py collectstatic --no-input
"${VENV_DIR}/bin/python" manage.py migrate --no-input

if [ -d "${APP_DIR}/herbal_site" ]; then
    echo "[3.5/5] Syncing VANMOOL Herbal static bundle to /var/www/prcsurgical/herbal..."
    rm -rf /var/www/prcsurgical/herbal.new
    cp -a "${APP_DIR}/herbal_site" /var/www/prcsurgical/herbal.new
    rm -rf /var/www/prcsurgical/herbal
    mv /var/www/prcsurgical/herbal.new /var/www/prcsurgical/herbal
fi

echo "[4/5] Reloading Gunicorn and Nginx..."
sudo systemctl restart prcsurgical
sudo nginx -t
sudo systemctl reload nginx

echo "[5/5] Verifying live local WSGI health..."
sleep 2
curl -fsS -H "Host: localhost" http://127.0.0.1/robots.txt | head -n 5
echo "Lightsail deploy completed cleanly."
