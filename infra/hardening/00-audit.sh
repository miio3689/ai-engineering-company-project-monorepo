#!/usr/bin/env bash
# Diagnóstico de SOLO LECTURA del VPS: usuarios, SSH, firewall, puertos, Docker y permisos.
# No muestra contraseñas, claves ni el contenido de ningún .env.
# Uso: sudo bash 00-audit.sh            (o como root: bash 00-audit.sh)
set -u

APP_USER="${APP_USER:-brasaland}"

section() { printf '\n== %s ==\n' "$1"; }

section "FECHA"; date -u '+%Y-%m-%dT%H:%M:%SZ'
section "SO"; lsb_release -ds 2>/dev/null || grep PRETTY_NAME /etc/os-release
section "USUARIO ACTUAL"; echo "${SUDO_USER:-$(whoami)}"
section "USUARIOS CON SHELL"; grep -E '/(bash|sh|zsh)$' /etc/passwd | cut -d: -f1
section "GRUPO sudo"; getent group sudo | cut -d: -f4
section "GRUPO docker"; getent group docker | cut -d: -f4
section "SSH (configuración efectiva)"
sshd -T 2>/dev/null | grep -Ei '^(port|permitrootlogin|passwordauthentication|kbdinteractiveauthentication|pubkeyauthentication|allowusers|maxauthtries|x11forwarding) '
section "FIREWALL"; ufw status verbose 2>/dev/null || echo "ufw no instalado"
section "PUERTOS EN ESCUCHA"; ss -tlnp
section "DOCKER"; docker ps --format 'table {{.Names}}\t{{.Ports}}' 2>/dev/null || echo "sin docker"
section "CARPETAS Y PERMISOS"
for path in /srv/brasaland /srv/brasaland/app /etc/brasaland /var/log/brasaland \
            /root/ai-engineering-company-project-monorepo "/home/${APP_USER}" "/home/${APP_USER}/.ssh"; do
  [ -e "$path" ] && ls -ld "$path"
done
section "ARCHIVOS SENSIBLES (solo permisos, nunca contenido)"
for file in /etc/brasaland/brasaland.env /srv/brasaland/app/.env /root/ai-engineering-company-project-monorepo/.env \
            /srv/brasaland/app/services/api/auth.json /root/ai-engineering-company-project-monorepo/services/api/auth.json \
            "/home/${APP_USER}/.ssh/authorized_keys" /etc/ssh/sshd_config.d/00-brasaland-hardening.conf; do
  [ -e "$file" ] && ls -l "$file"
done
exit 0
