#!/usr/bin/env bash
# Paso 1 del hardening: crea el usuario de operación sin root, con sudo y acceso SSH por clave.
# Ejecutar como root (todavía no se cambia nada de SSH: root sigue pudiendo entrar).
# Uso: bash 01-create-admin-user.sh /root/hardening/id_ed25519.pub [usuario]
set -euo pipefail

PUBKEY_FILE="${1:?Indica el archivo .pub con tu clave pública}"
APP_USER="${2:-brasaland}"

[ "$(id -u)" -eq 0 ] || { echo "Ejecuta este script como root." >&2; exit 1; }
[ -s "$PUBKEY_FILE" ] || { echo "No encuentro la clave pública en $PUBKEY_FILE" >&2; exit 1; }
grep -Eq '^(ssh-ed25519|ssh-rsa|ecdsa-sha2-[a-z0-9-]+) ' "$PUBKEY_FILE" \
  || { echo "$PUBKEY_FILE no parece una clave pública SSH (.pub)." >&2; exit 1; }

if id "$APP_USER" >/dev/null 2>&1; then
  echo "El usuario $APP_USER ya existe: solo se revisan su grupo sudo y su clave."
else
  adduser --disabled-password --gecos "" "$APP_USER"
fi

# sudo pide contraseña: la eliges tú ahora (no se guarda en ningún archivo del repo).
usermod -aG sudo "$APP_USER"
if ! passwd -S "$APP_USER" | awk '{exit ($2 == "P") ? 0 : 1}'; then
  echo "Elige la contraseña de sudo para $APP_USER (no se ve al escribir):"
  passwd "$APP_USER"
fi

# No se añade al grupo docker: pertenecer a él equivale a root sin contraseña.
# Docker se maneja con "sudo docker ...", que queda registrado en /var/log/auth.log.

HOME_DIR="/home/${APP_USER}"
install -d -m 700 -o "$APP_USER" -g "$APP_USER" "${HOME_DIR}/.ssh"
touch "${HOME_DIR}/.ssh/authorized_keys"
# Añade la clave sin duplicarla y sin retornos de carro de Windows.
KEY_LINE="$(tr -d '\r' < "$PUBKEY_FILE" | head -n 1)"
grep -qxF "$KEY_LINE" "${HOME_DIR}/.ssh/authorized_keys" || echo "$KEY_LINE" >> "${HOME_DIR}/.ssh/authorized_keys"
chown "$APP_USER:$APP_USER" "${HOME_DIR}/.ssh/authorized_keys"
chmod 600 "${HOME_DIR}/.ssh/authorized_keys"

# Copia los scripts de hardening a su home: él no puede leer /root.
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
install -d -m 750 -o "$APP_USER" -g "$APP_USER" "${HOME_DIR}/hardening"
install -m 750 -o "$APP_USER" -g "$APP_USER" "$SCRIPT_DIR"/*.sh "${HOME_DIR}/hardening/"

echo
echo "Listo. Usuario: $APP_USER · grupos: $(id -nG "$APP_USER")"
ls -ld "${HOME_DIR}/.ssh"; ls -l "${HOME_DIR}/.ssh/authorized_keys"
echo "Ahora, SIN cerrar esta sesión de root, prueba desde tu PC: ssh ${APP_USER}@<IP>"
