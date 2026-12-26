# Qube

Launcher di giochi a schermo intero, col controller, per Qube OS (Linux). Raccoglie in un'unica libreria i giochi
di Steam, Epic, GOG, Amazon (Heroic), Lutris (EA, Ubisoft, Battle.net), Minecraft (Prism Launcher), RetroArch e
quelli aggiunti a mano (i programmi Windows partono con Proton tramite umu-launcher).

Su Qube OS è già installato in `/usr/share/qube/app` e parte da solo (sessione gamescope). Per svilupparlo:

    python3 sviluppo/qube-dev.py          # Qube
    python3 sviluppo/qdk-dev.py           # Qube Developer Kit
    python3 sviluppo/qube-dev.py --installer   # l'installer di Qube OS (con dati veri: attenzione ai dischi)

Dipendenze: `requirements.txt` (su Qube OS sono già nell'immagine).

La storia delle versioni per Windows (fino alla 1.0) è nella cronologia di git.
