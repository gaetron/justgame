# just game

Libreria di webgame offline: incolli l'URL, scarica i file, giochi dallo scaffale. F10 apre il menu.

## Linux (tutte le distro)

    cd /tmp && rm -rf jgs && mkdir jgs && curl -fsSL https://codeload.github.com/gaetron/justgame/tar.gz/refs/heads/main | tar -xz -C jgs && tar -czf jgs/app.tgz -C jgs/justgame-main justgame && sudo env JG_TARBALL=/tmp/jgs/app.tgz sh jgs/justgame-main/justgame/install.sh

Poi: da terminale
avvia `justgame` o con l'app, Aggiornare: `justgame --update`, Disinstallare: `justgame --uninstall`

Installa in /opt/justgame. Serve solo Python 3.8+ (l'installer lo aggiunge se manca).

## Windows

Estrai la cartella e avvia `avvia.bat`.

## Android

Installa Termux, poi `pkg install python` e `./avvia.sh`.
