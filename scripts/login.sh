#!/usr/bin/env bash
# Inici de sessió interactiu a Suunto. Executa-ho TU en un terminal propi:
#   ./scripts/login.sh
# La contrasenya es demana amb eco desactivat per suuntool i no passa per cap
# altre programa. Només es desa la clau de sessió (0600) al directori privat.
set -euo pipefail
umask 077

CONF="${SUUNTO_LOCAL_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/suunto-local}"
mkdir -p "$CONF" && chmod 700 "$CONF"
export SUUNTOOL_SESSION_FILE="$CONF/session.json"

if [[ ! -t 0 ]]; then
  echo "Cal un terminal interactiu (la contrasenya es llegeix sense eco)." >&2
  exit 2
fi
command -v suuntool >/dev/null || { echo "suuntool no és al PATH" >&2; exit 1; }

read -rp "Correu del compte Suunto: " EMAIL
# stdout (que conté la clau de sessió completa) es descarta.
suuntool login --email "$EMAIL" --quiet >/dev/null
chmod 600 "$SUUNTOOL_SESSION_FILE"
unset EMAIL

if suuntool whoami --format json >/dev/null 2>&1; then
  echo "OK: sessió vàlida, desada a $SUUNTOOL_SESSION_FILE (permisos 0600)."
else
  echo "Error: la sessió no s'ha pogut validar amb /v1/user." >&2
  exit 4
fi
