#!/bin/sh
# just game - installer per Linux (qualsiasi distro, solo sh POSIX)
#
#   sudo sh install.sh          installa o aggiorna in /opt/justgame
#   justgame --update           aggiorna (dopo l'installazione)
#
# Scarica l'app da GitHub, la mette in /opt/justgame, crea il comando "justgame",
# la voce nel menu delle app e l'icona. Libreria e giochi scaricati NON vengono toccati.
set -eu

REPO="gaetron/justgame"
D="${DESTDIR:-}"                       # solo per i test
DEST="$D/opt/justgame"
BIN="$D/usr/local/bin/justgame"
DESKTOP="$D/usr/share/applications/justgame.desktop"
ICON_DIR="$D/usr/share/icons/hicolor/512x512/apps"
PIX_DIR="$D/usr/share/pixmaps"

say()  { printf '%s\n' "$*"; }
warn() { printf 'ATTENZIONE: %s\n' "$*" >&2; }
die()  { printf 'ERRORE: %s\n' "$*" >&2; exit 1; }

[ "$(uname -s)" = "Linux" ] || die "questo installer è solo per Linux."
[ "$(id -u)" -eq 0 ] || die "servono i permessi di root. Esegui:  sudo sh install.sh   (oppure: su -c 'sh install.sh')"

# ------------------------------------------------------------ pacchetti mancanti
install_pkg() {   # $1 = python | curl | tar
  case "$1" in python) A=python3; P=python ;; *) A="$1"; P="$1" ;; esac
  if   command -v apt-get     >/dev/null 2>&1; then apt-get update -qq || true; apt-get install -y "$A"
  elif command -v dnf         >/dev/null 2>&1; then dnf install -y "$A"
  elif command -v yum         >/dev/null 2>&1; then yum install -y "$A"
  elif command -v pacman      >/dev/null 2>&1; then pacman -Sy --noconfirm "$P"
  elif command -v zypper      >/dev/null 2>&1; then zypper -n install "$A"
  elif command -v apk         >/dev/null 2>&1; then apk add "$A"
  elif command -v xbps-install >/dev/null 2>&1; then xbps-install -Sy "$A"
  else return 1; fi
}

find_python() {
  for c in python3 python; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; then
      command -v "$c"; return 0
    fi
  done
  return 1
}

PY="$(find_python || true)"
if [ -z "$PY" ]; then
  say "Python 3.8+ non trovato: provo a installarlo..."
  install_pkg python || true
  PY="$(find_python || true)"
  [ -n "$PY" ] || die "installa Python 3.8 o superiore con il gestore pacchetti della tua distro e rilancia."
fi

command -v tar >/dev/null 2>&1 || { install_pkg tar || true; command -v tar >/dev/null 2>&1 || die "manca 'tar'."; }
if ! command -v curl >/dev/null 2>&1 && ! command -v wget >/dev/null 2>&1; then
  install_pkg curl || true
  command -v curl >/dev/null 2>&1 || command -v wget >/dev/null 2>&1 || die "manca 'curl' (o 'wget')."
fi

fetch() {         # fetch URL FILE
  if command -v curl >/dev/null 2>&1; then curl -fsSL "$1" -o "$2"; else wget -q "$1" -O "$2"; fi
}
fetch_text() {    # fetch_text URL
  if command -v curl >/dev/null 2>&1; then curl -fsSL "$1"; else wget -qO- "$1"; fi
}

# ------------------------------------------------------------ download
TMP="$(mktemp -d 2>/dev/null || mktemp -d -t justgame)"
trap 'rm -rf "$TMP"' EXIT INT TERM
mkdir -p "$TMP/x"
BRANCH=""

if [ -n "${JG_TARBALL:-}" ]; then                  # solo per i test / uso offline
  cp "$JG_TARBALL" "$TMP/src.tgz"
  BRANCH="main"
else
  say "Scarico just game da github.com/$REPO ..."
  DEFAULT="$(fetch_text "https://api.github.com/repos/$REPO" 2>/dev/null | sed -n 's/.*"default_branch": *"\([^"]*\)".*/\1/p' | head -n 1 || true)"
  for B in $DEFAULT main master; do
    [ -n "$B" ] || continue
    if fetch "https://codeload.github.com/$REPO/tar.gz/refs/heads/$B" "$TMP/src.tgz" 2>/dev/null; then
      BRANCH="$B"; break
    fi
  done
  [ -n "$BRANCH" ] || die "download non riuscito. Controlla la connessione e che la repository $REPO sia pubblica."
fi

tar -xzf "$TMP/src.tgz" -C "$TMP/x" || die "archivio non valido."
SRC="$(ls -d "$TMP"/x/*/ 2>/dev/null | head -n 1)"
[ -n "$SRC" ] && [ -f "$SRC/main.py" ] || die "main.py non trovato nella radice della repository."
SRC="${SRC%/}"

# ------------------------------------------------------------ installazione
mkdir -p "$DEST"
rm -rf "$DEST/launcher" "$DEST/ui"          # codice pulito; games/, library.json, config.json restano
cp -a "$SRC"/. "$DEST"/
mkdir -p "$DEST/games" "$DEST/data" "$DEST/tools"
chmod +x "$DEST/main.py" "$DEST"/*.sh 2>/dev/null || true

if [ ! -f "$DEST/config.json" ]; then
  printf '{\n  "port": 8765,\n  "update_repo": "%s",\n  "update_branch": "%s"\n}\n' "$REPO" "$BRANCH" > "$DEST/config.json"
fi

# proprietario: l'utente che ha lanciato sudo, così libreria, giochi e updater possono scrivere
OWNER="${SUDO_USER:-}"
if [ -z "$OWNER" ] || [ "$OWNER" = "root" ]; then OWNER="$(logname 2>/dev/null || true)"; fi
if [ -n "$OWNER" ] && [ "$OWNER" != "root" ] && id "$OWNER" >/dev/null 2>&1; then
  chown -R "$OWNER:$(id -gn "$OWNER")" "$DEST" 2>/dev/null || chmod -R a+rwX "$DEST"
else
  warn "utente non rilevato: rendo $DEST scrivibile da tutti."
  chmod -R a+rwX "$DEST"
fi

# ------------------------------------------------------------ comando "justgame"
mkdir -p "$(dirname "$BIN")"
cat > "$BIN" <<'EOF'
#!/bin/sh
# just game - avvio da terminale
APP=/opt/justgame
run_root() {
  if [ "$(id -u)" -eq 0 ]; then exec sh "$@"
  elif command -v sudo >/dev/null 2>&1; then exec sudo sh "$@"
  else exec su -c "sh $*"; fi
}
case "${1:-}" in
  --update)    run_root "$APP/install.sh" ;;
  --uninstall) run_root "$APP/uninstall.sh" ;;
esac
PY="$(command -v python3 || command -v python)" || { echo "justgame: Python non trovato" >&2; exit 1; }
exec "$PY" "$APP/main.py" "$@"
EOF
chmod 755 "$BIN"

# ------------------------------------------------------------ icona e voce nel menu
if [ -f "$SRC/assets/justgame.png" ]; then
  mkdir -p "$ICON_DIR" "$PIX_DIR"
  cp "$SRC/assets/justgame.png" "$ICON_DIR/justgame.png"
  cp "$SRC/assets/justgame.png" "$PIX_DIR/justgame.png"
  chmod 644 "$ICON_DIR/justgame.png" "$PIX_DIR/justgame.png"
else
  warn "assets/justgame.png non trovato nella repository: installo senza icona."
fi

mkdir -p "$(dirname "$DESKTOP")"
cat > "$DESKTOP" <<'EOF'
[Desktop Entry]
Type=Application
Version=1.0
Name=just game
GenericName=Libreria di webgame
Comment=Libreria di webgame offline
Exec=justgame
Icon=justgame
Terminal=false
Categories=Game;
Keywords=game;webgame;giochi;
StartupNotify=true
EOF
chmod 644 "$DESKTOP"

if [ -z "$D" ]; then
  command -v gtk-update-icon-cache  >/dev/null 2>&1 && gtk-update-icon-cache -q -f -t /usr/share/icons/hicolor >/dev/null 2>&1 || true
  command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q /usr/share/applications >/dev/null 2>&1 || true
fi

VER="$(head -n 1 "$DEST/VERSION" 2>/dev/null || echo '?')"
say ""
say "just game $VER installato in /opt/justgame"
say "  avvio:        justgame            (o dal menu delle app)"
say "  aggiornare:   justgame --update"
say "  disinstallare: justgame --uninstall"
