#!/usr/bin/env bash
# Paso 2 del hardening: SSH solo por clave, sin root directo y solo para el usuario de operación.
# Ejecutar DESDE una sesión del usuario nuevo que ya entró por clave:  sudo bash ~/hardening/02-harden-ssh.sh
# Mantén abierta otra sesión de root hasta comprobar que todo funciona.
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Ejecútalo con sudo." >&2; exit 1; }
APP_USER="${SUDO_USER:-}"
[ -n "$APP_USER" ] && [ "$APP_USER" != "root" ] \
  || { echo "Ejecútalo con sudo desde el usuario de operación, no como root directo." >&2; exit 1; }

# Salvaguarda: sin una clave autorizada te quedarías fuera del servidor.
KEYS="/home/${APP_USER}/.ssh/authorized_keys"
[ -s "$KEYS" ] || { echo "$KEYS está vacío: no desactivo nada." >&2; exit 1; }

CONF=/etc/ssh/sshd_config.d/00-brasaland-hardening.conf
# Ubuntu 22.04 incluye sshd_config.d al principio y sshd se queda con el PRIMER valor:
# el prefijo 00- gana a 50-cloud-init.conf, que en DigitalOcean activa PasswordAuthentication.
cat > "$CONF" <<EOF
# Gestionado por infra/hardening/02-harden-ssh.sh
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
AuthenticationMethods publickey
AllowUsers ${APP_USER}
MaxAuthTries 3
LoginGraceTime 30
X11Forwarding no
EOF
chmod 644 "$CONF"

# Valida antes de recargar: una configuración rota no debe aplicarse.
sshd -t
systemctl reload ssh

echo "SSH endurecido. Configuración efectiva:"
sshd -T | grep -Ei '^(permitrootlogin|passwordauthentication|kbdinteractiveauthentication|pubkeyauthentication|allowusers|maxauthtries) '
echo
echo "Comprueba desde tu PC, en OTRA ventana, antes de cerrar ninguna sesión:"
echo "  ssh root@<IP>                                   -> debe fallar (Permission denied)"
echo "  ssh -o PubkeyAuthentication=no ${APP_USER}@<IP> -> debe fallar (Permission denied (publickey))"
echo "  ssh ${APP_USER}@<IP>                            -> debe entrar"
