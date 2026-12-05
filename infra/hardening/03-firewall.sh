#!/usr/bin/env bash
# Paso 3 del hardening: UFW deniega todo lo entrante salvo SSH (con límite de intentos) y HTTP/HTTPS.
# Uso: sudo bash ~/hardening/03-firewall.sh
#
# OJO: los puertos que publica Docker (p. ej. "8000:8000") se saltan UFW porque Docker escribe
# sus propias reglas de iptables. Por eso el compose de producción publica la API y las
# interfaces solo en 127.0.0.1 y el único punto de entrada público es el proxy HTTPS (80/443).
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Ejecútalo con sudo." >&2; exit 1; }

apt-get install -y ufw >/dev/null

ufw --force reset >/dev/null
ufw default deny incoming
ufw default allow outgoing
ufw limit 22/tcp comment 'SSH (operacion, con limite de intentos)'
ufw allow 80/tcp comment 'HTTP -> redirige a HTTPS'
ufw allow 443/tcp comment 'HTTPS: API, dashboard SSE/WebSocket y webs'
ufw --force enable

ufw status verbose
