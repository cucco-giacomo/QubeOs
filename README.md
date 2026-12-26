# Qube OS

Sistema operativo da salotto: si accende direttamente in Qube (a schermo intero, col controller), gioca ai giochi
di tutti i negozi e ha un desktop completo quando serve. Basato su Fedora Atomic e Bazzite (Universal Blue).

## Cartelle

- `qube/` – Qube (PySide6): interfaccia, libreria, Store, impostazioni, installer (`src/installer.py`)
- `os/Containerfile`, `os/build.sh` – l'immagine bootc del sistema (tre varianti di driver video)
- `os/files/` – file del sistema: sessione di Qube, modalità desktop, primo avvio, menu d'avvio, installazione
- `os/iso/` – l'immagine live e la configurazione della ISO (Titanoboa)
- `os/legal/` – termini di servizio e privacy mostrati dall'installer
- `.github/workflows/build.yml` – costruzione automatica di immagini e ISO

## Come si costruisce

1. Crea un repository su GitHub (anche privato) e caricaci questa cartella.
2. Le immagini si costruiscono da sole a ogni push e ogni notte (Actions › Qube OS) e vanno su
   `ghcr.io/<tuo-utente>/qubeos`, `qubeos-nvidia`, `qubeos-nvidia-legacy`. Rendi pubblici i tre pacchetti
   (GitHub › Packages › Package settings) così i PC li scaricano senza accesso.
3. La ISO: Actions › Qube OS › Run workflow › «Costruisci anche la ISO». Il file è tra gli artefatti
   dell'esecuzione (`qubeos-installer.iso`, circa 8–10 GB). Scrivila su una chiavetta (Fedora Media Writer,
   balenaEtcher o `dd`).

In locale (Fedora/Bazzite, con podman):

    sudo podman build -f os/Containerfile --build-arg BASE=bazzite -t qubeos .
    sudo podman build --cap-add sys_admin --security-opt label=disable -f os/iso/Containerfile \
        --build-arg IMAGE=localhost/qubeos -t qubeos-live .
    git clone https://github.com/ublue-os/titanoboa && cd titanoboa && sudo TITANOBOA_CTR_IMAGE=qubeos-live ./main.sh

## Come funziona

- **Avvio**: GRUB col tema di Qube (sfondo e colori del tema scelto, rigenerato quando cambi tema). Nascosto di
  serie; se `os-prober` trova un altro sistema il menu compare al riavvio e Qube lo dice. Impostazioni ›
  Sistema › Menu d'avvio: solo con altri sistemi / sempre / mai.
- **Sessione**: SDDM entra da solo nella sessione «Qube» (`qube-session`: gamescope con Qube dentro).
- **Modalità desktop**: dalla Guida (solo senza giochi in corso) o da Impostazioni › Sistema. Si torna con
  «Torna a Qube» sul desktop. «Accedi da desktop» per i negozi che chiedono mouse e tastiera: il desktop si apre
  con l'app già aperta e, quando la chiudi, si torna a Qube.
- **Negozi**: Qube fa solo il catalogo. Steam, Heroic (Epic, GOG, Amazon), Lutris (EA, Ubisoft, Battle.net),
  Prism Launcher, emulatori, Kodi, VLC, Chrome si installano dallo Store di Qube (Flathub).
- **Driver**: l'installer guarda la scheda video e sceglie la variante; Impostazioni › Sistema › Driver e hardware
  la cambia (bootc switch, vale dal riavvio). Wi-Fi, Bluetooth, controller Xbox/PlayStation/Switch e audio sono
  uguali in tutte le varianti.
- **Aggiornamenti**: automatici (bootc), applicati al riavvio; la versione precedente resta per tornare indietro.
- **Installer**: ISO live che si apre direttamente nell'installer di Qube, tutto col controller: lingua,
  controller (anche Bluetooth), prova, termini, privacy, rete, hardware, disco (tutto il disco o accanto a un
  altro sistema), nome, password, riepilogo, installazione. Al primo avvio la configurazione di Qube riprende
  da dove era: schermo, audio, libreria, tema.

## Limiti noti (da provare su una macchina vera)

- Niente di questo è stato ancora avviato su un PC o in una macchina virtuale: la ISO va costruita su GitHub.
- Nell'installer funzionano i controller Bluetooth e col cavo di tutte le marche; il ricevitore USB Xbox
  (driver xone) funziona dal sistema installato, perché la ISO usa il kernel firmato di Fedora per partire con
  Secure Boot.
- Con Secure Boot acceso, al primo riavvio compare MokManager (schermata blu, con la tastiera): «Enroll MOK»,
  password `universalblue`. È la chiave di Universal Blue che firma il kernel di Bazzite.
- «Accanto a un altro sistema» usa lo spazio libero alla fine del disco (va liberato prima, da Windows) e la
  partizione EFI esistente.
- I termini di servizio e la privacy in `os/legal/` sono una bozza: falli rivedere da un legale prima di
  distribuire.
