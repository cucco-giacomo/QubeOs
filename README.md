<p align="center"><img src="docs/logo.svg" width="120" alt=""></p>

<h1 align="center">Qube OS</h1>

<p align="center"><b>Italiano</b> · <a href="README.en.md">English</a></p>

<p align="center">Il PC da salotto che si usa come una console.<br>
Si accende direttamente nei tuoi giochi, si comanda col controller e mette insieme i giochi di tutti i negozi.</p>

---

## Cos'è

Qube OS è un sistema operativo gratuito per giocare sulla TV o sul monitor, col controller in mano. Quando accendi
il PC trovi subito Qube: la tua libreria, la musica, i video, le app della TV e le impostazioni, tutto a schermo
intero e senza mouse. Quando ti serve un computer vero c'è anche il desktop completo.

È costruito su [Fedora Linux](https://fedoraproject.org) e [Bazzite](https://bazzite.gg): aggiornamenti
automatici e sicuri, driver per il gaming e Proton per i giochi Windows.

## Cosa puoi fare

- **Tutti i tuoi giochi in un posto solo**: Steam, Epic Games, GOG, Amazon Prime Gaming, EA, Ubisoft,
  Battle.net, Minecraft, gli emulatori e i giochi che aggiungi tu.
- **I negozi li scegli tu**: dallo Store di Qube installi Steam, Heroic, Lutris, Prism Launcher, RetroArch e gli
  emulatori, Kodi, VLC e altro. Qube li riconosce e mette i loro giochi in libreria.
- **Accesso ai negozi**: Steam si apre e si usa col controller. Per quelli che chiedono mouse e tastiera c'è il
  tasto «Accedi da desktop»: si apre il desktop con il negozio, fai l'accesso, lo chiudi e torni a Qube.
- **Modalità desktop**: dalla Guida (quando non stai giocando) o da Impostazioni › Sistema. Per tornare indietro
  c'è «Torna a Qube» sul desktop.
- **Controller di ogni marca**: Xbox, PlayStation, Switch e generici, col cavo o in Bluetooth. Puoi cambiare i
  tasti gioco per gioco.
- **Prestazioni**: FPS e utilizzo di processore e scheda video durante il gioco e in una scheda apposita.
- **TV, musica e dischi**: app della TV, IPTV, CD audio e DVD.
- **Temi**: cambi colori, dashboard, suoni e caratteri. Anche il menu d'avvio prende i colori del tema.

## Di cosa hai bisogno

- Un PC a 64 bit con avvio UEFI, almeno 8 GB di RAM e un disco da almeno 64 GB (consigliato un SSD).
- Una scheda video AMD, Intel o NVIDIA. Per le NVIDIA si consigliano le GeForce GTX 750 e successive.
- Una chiavetta USB da almeno 16 GB per l'installazione.
- Un controller, oppure tastiera e mouse.

Funzionano quasi tutti i giochi per Windows grazie a Proton. Non funzionano i giochi con sistemi anti-cheat a
livello del kernel (alcuni sparatutto online): controlla su [areweanticheatyet.com](https://areweanticheatyet.com)
o su [ProtonDB](https://www.protondb.com).

## Installazione

1. **Scarica** la ISO dalla pagina [Releases](../../releases). Ce ne sono due:
   - **completa** (circa 8–10 GB): contiene già il sistema, si installa anche senza Internet;
   - **leggera** (circa 4–5 GB): scarica il sistema durante l'installazione, serve una connessione.
2. **Scrivila su una chiavetta** con [Fedora Media Writer](https://fedoraproject.org/workstation/download) o
   [Rufus](https://rufus.ie) (se Rufus lo chiede, scegli la modalità DD). Il contenuto della chiavetta verrà
   cancellato.
3. **Avvia il PC dalla chiavetta**: all'accensione premi il tasto del menu d'avvio (di solito F12, F11, F8 o Esc,
   dipende dal PC) e scegli la chiavetta.
4. **Segui l'installer col controller**:
   - scegli la lingua;
   - collega il controller (anche Bluetooth) e provalo;
   - leggi e accetta i termini;
   - connettiti a Internet;
   - Qube OS riconosce il tuo hardware e sceglie i driver;
   - scegli il disco: tutto il disco, oppure accanto a un altro sistema se c'è spazio libero;
   - scrivi il tuo nome e, se vuoi, una password.
5. **Togli la chiavetta e riavvia.** Qube OS si accende e finisci di configurarlo: schermo, audio, libreria e tema.
   Controller e reti Wi-Fi collegati nell'installer restano collegati.

<p align="center"><img src="docs/installer.jpg" width="720" alt="Alcune schermate dell'installer"></p>

### Prima di installare

- **Fai una copia dei tuoi file.** Se installi su tutto il disco, il contenuto viene cancellato.
- **Accanto a Windows**: prima libera spazio da Windows (Gestione disco › Riduci volume, almeno 64 GB alla fine
  del disco). Se il disco è protetto con BitLocker, disattivalo prima.
- **Secure Boot**: Qube OS funziona anche con Secure Boot acceso. Al primo riavvio dopo l'installazione compare
  una schermata blu (MokManager). Con la tastiera scegli «Enroll MOK», poi «Continue», «Yes», scrivi la password
  `universalblue` e scegli «Reboot». Succede solo la prima volta.
- **Ricevitore USB Xbox**: nell'installer usa il controller col cavo o in Bluetooth. Il ricevitore funziona dal
  sistema installato.

## Domande frequenti

**Come accendo il menu per scegliere tra Qube OS e Windows?**
Se Qube OS trova un altro sistema sul PC, il menu d'avvio compare da solo all'accensione e Qube te lo dice.
Puoi scegliere quando mostrarlo in Impostazioni › Sistema › Menu d'avvio (solo con altri sistemi, sempre o mai).
Anche con il menu nascosto puoi vederlo tenendo premuto Esc all'accensione.

**Come si aggiorna?**
Da solo: gli aggiornamenti si scaricano in background e valgono dal riavvio successivo. Se dopo un aggiornamento
qualcosa non va, in Impostazioni › Sistema scegli «Torna alla versione precedente».

**Ho cambiato scheda video.**
Impostazioni › Sistema › Driver e hardware: Qube OS ti propone i driver giusti per la nuova scheda.

**Un gioco non parte.**
Cerca il gioco su [ProtonDB](https://www.protondb.com). Spesso basta un'altra versione di Proton, che puoi
installare con ProtonUp-Qt dallo Store di Qube.

**Come torno alle impostazioni di fabbrica?**
Impostazioni › Sistema › Ripristina le impostazioni di fabbrica: Qube ricomincia dalla prima configurazione.
I giochi installati restano.

## Privacy

Qube OS non ha account, non raccoglie dati e non mostra pubblicità. Si collega a Internet solo per gli
aggiornamenti, per le app che installi, per le copertine dei giochi e per il meteo della città che scegli.
I dettagli sono in [privacy](os/legal/privacy-it.txt) e nei [termini di servizio](os/legal/termini-it.txt).

## Riconoscimenti

Qube OS è costruito su Fedora Linux, Bazzite e Universal Blue, gamescope, Proton, MangoHud, KDE Plasma e molti
altri progetti liberi: l'elenco è in [CREDITS](os/files/usr/share/qube-os/CREDITS). Qube OS non è affiliato né
approvato da questi progetti né dai negozi e dai produttori citati. I loro nomi sono marchi dei rispettivi
proprietari.
