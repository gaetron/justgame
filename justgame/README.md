# just game

Libreria di webgame offline: incolli l'URL, scarica i file, giochi dallo scaffale. F10 apre il menu.

## Linux (tutte le distro)

    curl -fsSL https://raw.githubusercontent.com/gaetron/justgame/main/install.sh | sudo sh

Poi: `justgame` da terminale oppure dal menu delle app.
Aggiornare: `justgame --update` - Disinstallare: `justgame --uninstall`

Installa in /opt/justgame. Serve solo Python 3.8+ (l'installer lo aggiunge se manca).

## Windows

Estrai la cartella e avvia `avvia.bat`.

## Android

Installa Termux, poi `pkg install python` e `./avvia.sh`.
