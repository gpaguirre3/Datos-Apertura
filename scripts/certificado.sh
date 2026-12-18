#!/usr/bin/env bash
# Saca la autoridad con la que Caddy firma el HTTPS de la red interna, para
# instalarla en los equipos que entran a la app. Se usa con DOMINIO=https://IP.
set -euo pipefail
cd "$(dirname "$0")/.."

destino="apertura-ca.crt"
if ! docker compose exec -T caddy cat /data/caddy/pki/authorities/local/root.crt > "$destino" 2>/dev/null \
   || [ ! -s "$destino" ]; then
    rm -f "$destino"
    echo "Todavía no hay certificado. Revisa que DOMINIO empiece por https://," >&2
    echo "reinicia caddy y entra una vez a la app antes de repetir." >&2
    exit 1
fi
echo "Listo: $(pwd)/$destino"
echo "Cópialo a cada PC con Windows e instálalo en"
echo "'Entidades de certificación raíz de confianza' (equipo local)."
