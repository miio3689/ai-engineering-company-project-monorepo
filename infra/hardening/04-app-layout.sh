#!/usr/bin/env bash
# Paso 4 del hardening: separa código, configuración sensible y logs, y redespliega detrás de HTTPS.
#
#   /srv/brasaland/app            código (clon git)            brasaland:brasaland 750
#   /etc/brasaland/brasaland.env  secretos y configuración     root:root           600 (carpeta 700)
#   /var/log/brasaland/caddy      logs de acceso del proxy     root:brasaland      750
#
# El operador actualiza el código sin sudo, pero no puede leer los secretos ni alterar los logs.
# La instalación antigua (/root/ai-engineering-company-project-monorepo) NO se borra: queda como copia.
#
# Uso (como brasaland): sudo bash ~/hardening/04-app-layout.sh [rama]
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Ejecútalo con sudo." >&2; exit 1; }
APP_USER="${SUDO_USER:-}"
[ -n "$APP_USER" ] && [ "$APP_USER" != "root" ] || { echo "Ejecútalo con sudo desde el usuario de operación." >&2; exit 1; }

BRANCH="${1:-feature/owasp-top10-audit}"
REPO_URL="https://github.com/miio3689/ai-engineering-company-project-monorepo.git"
OLD_APP="/root/ai-engineering-company-project-monorepo"
SRV_DIR="/srv/brasaland"
APP_DIR="${SRV_DIR}/app"
CONF_DIR="/etc/brasaland"
ENV_FILE="${CONF_DIR}/brasaland.env"
LOG_DIR="/var/log/brasaland"
PUBLIC_IP="${BRASALAND_IP:-$(hostname -I | awk '{print $1}')}"
DOMAIN="${BRASALAND_DOMAIN:-${PUBLIC_IP//./-}.sslip.io}"
COMPOSE_BIN="/usr/local/bin/brasaland-compose"

step() { printf '\n== %s ==\n' "$1"; }

step "1. Código en ${APP_DIR} (propietario ${APP_USER})"
install -d -m 755 -o root -g root "$SRV_DIR"
if [ -d "${APP_DIR}/.git" ]; then
  sudo -u "$APP_USER" git -C "$APP_DIR" fetch --quiet origin "$BRANCH"
  sudo -u "$APP_USER" git -C "$APP_DIR" checkout --quiet "$BRANCH"
  sudo -u "$APP_USER" git -C "$APP_DIR" pull --quiet --ff-only origin "$BRANCH"
else
  install -d -m 750 -o "$APP_USER" -g "$APP_USER" "$APP_DIR"
  sudo -u "$APP_USER" git clone --quiet --branch "$BRANCH" "$REPO_URL" "$APP_DIR"
fi
chmod 750 "$APP_DIR"
sudo -u "$APP_USER" git -C "$APP_DIR" log --oneline -1

step "2. Configuración sensible en ${ENV_FILE}"
install -d -m 700 -o root -g root "$CONF_DIR"
if [ ! -f "$ENV_FILE" ]; then
  [ -f "${OLD_APP}/.env" ] || { echo "No hay ${OLD_APP}/.env que migrar." >&2; exit 1; }
  install -m 600 -o root -g root "${OLD_APP}/.env" "$ENV_FILE"
fi
# Cambia o añade una variable sin mostrar nunca el contenido del archivo.
set_env() {
  if grep -q "^$1=" "$ENV_FILE"; then sed -i "s|^$1=.*|$1=$2|" "$ENV_FILE"; else printf '%s=%s\n' "$1" "$2" >> "$ENV_FILE"; fi
}
set_env COMPOSE_PROJECT_NAME brasaland
set_env API_ENV_FILE "$ENV_FILE"
set_env UIS_ENV_FILE "$ENV_FILE"
set_env BRASALAND_DOMAIN "$DOMAIN"
set_env BRASALAND_LOG_DIR "$LOG_DIR"
set_env NEXT_PUBLIC_API_BASE_URL "https://api.${DOMAIN}"
set_env CORS_ALLOWED_ORIGINS "https://backoffice.${DOMAIN},https://${DOMAIN}"
set_env FRONTEND_BASE_URL "https://backoffice.${DOMAIN}"
set_env VITE_ALLOWED_HOSTS "$DOMAIN"
set_env NEXT_ALLOWED_DEV_ORIGINS "backoffice.${DOMAIN}"
set_env WATCH_POLLING false
chown root:root "$ENV_FILE"; chmod 600 "$ENV_FILE"
echo "Variables configuradas (solo nombres): $(cut -d= -f1 "$ENV_FILE" | grep -v '^#' | tr '\n' ' ')"

step "3. Datos TinyDB (usuarios, incidencias, proveedores): solo root"
for db in auth.json incidents.json suppliers.json; do
  src="${OLD_APP}/services/api/${db}"; dst="${APP_DIR}/services/api/${db}"
  if [ -f "$src" ] && [ ! -f "$dst" ]; then install -m 600 -o root -g root "$src" "$dst"; fi
  if [ -f "$dst" ]; then chown root:root "$dst"; chmod 600 "$dst"; ls -l "$dst"; fi
done

step "4. Logs en ${LOG_DIR}"
install -d -m 750 -o root -g "$APP_USER" "$LOG_DIR"
install -d -m 750 -o root -g "$APP_USER" "${LOG_DIR}/caddy"
ls -ld "$LOG_DIR" "${LOG_DIR}/caddy"

step "5. Atajo ${COMPOSE_BIN} (siempre con sudo)"
cat > "$COMPOSE_BIN" <<EOF
#!/usr/bin/env bash
# Docker Compose de producción de Brasaland: código en ${APP_DIR}, secretos en ${ENV_FILE}.
exec docker compose --project-directory "${APP_DIR}" --env-file "${ENV_FILE}" \\
  -f "${APP_DIR}/docker-compose.yml" -f "${APP_DIR}/docker-compose.prod.yml" "\$@"
EOF
chown root:root "$COMPOSE_BIN"; chmod 755 "$COMPOSE_BIN"

step "6. Validar el proxy HTTPS antes de tocar nada"
docker run --rm -e "BRASALAND_DOMAIN=${DOMAIN}" -v "${APP_DIR}/infra/caddy/Caddyfile:/etc/caddy/Caddyfile:ro" \
  caddy:2.10-alpine caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile

step "7. Parar la instalación antigua (sus archivos se conservan)"
if [ -f "${OLD_APP}/docker-compose.yml" ]; then
  (cd "$OLD_APP" && docker compose -f docker-compose.yml -f docker-compose.prod.yml down) || true
fi

step "8. Arrancar API, interfaces y proxy HTTPS"
"$COMPOSE_BIN" up -d --build api uis caddy
"$COMPOSE_BIN" ps

cat <<EOF

Listo. URLs públicas (el certificado tarda ~1 minuto la primera vez):
  Website     https://${DOMAIN}
  Backoffice  https://backoffice.${DOMAIN}
  API         https://api.${DOMAIN}
Si algo falla, vuelve a la instalación anterior con:
  sudo brasaland-compose down && cd ${OLD_APP} && sudo docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d
EOF
