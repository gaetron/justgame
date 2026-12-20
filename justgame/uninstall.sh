#!/bin/sh
# just game - disinstallazione (Linux)
#   sudo sh /opt/justgame/uninstall.sh        chiede conferma
#   sudo sh /opt/justgame/uninstall.sh -y     senza conferma
set -eu

D="${DESTDIR:-}"
DEST="$D/opt/justgame"

[ "$(id -u)" -eq 0 ] || { echo "ERRORE: servono i permessi di root (sudo sh uninstall.sh)" >&2; exit 1; }

if [ "${1:-}" != "-y" ]; then
  printf 'Elimino just game e TUTTI i giochi scaricati in %s. Continuare? [s/N] ' "/opt/justgame"
  ans=""
  read -r ans < /dev/tty 2>/dev/null || { echo; echo "Annullato (nessun terminale: usa -y per confermare)."; exit 1; }
  case "$ans" in s|S|si|SI|y|Y|yes) ;; *) echo "Annullato."; exit 0 ;; esac
fi

cd /
rm -f "$D/usr/local/bin/justgame" \
      "$D/usr/share/applications/justgame.desktop" \
      "$D/usr/share/icons/hicolor/512x512/apps/justgame.png" \
      "$D/usr/share/pixmaps/justgame.png"
rm -rf "$DEST"

if [ -z "$D" ]; then
  command -v gtk-update-icon-cache  >/dev/null 2>&1 && gtk-update-icon-cache -q -f -t /usr/share/icons/hicolor >/dev/null 2>&1 || true
  command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q /usr/share/applications >/dev/null 2>&1 || true
fi
echo "just game disinstallato."
