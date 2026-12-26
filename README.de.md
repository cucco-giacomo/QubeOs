<p align="center"><img src="docs/logo.svg" width="120" alt=""></p>

<h1 align="center">Qube OS</h1>

<p align="center"><a href="README.md">English</a> · <a href="README.it.md">Italiano</a> · <b>Deutsch</b> · <a href="README.fr.md">Français</a> · <a href="README.es.md">Español</a> · <a href="README.pl.md">Polski</a> · <a href="README.ru.md">Русский</a></p>

<p align="center">Der Wohnzimmer-PC, der sich wie eine Konsole bedienen lässt.<br>
Er startet direkt in deine Spiele, wird mit dem Controller gesteuert und vereint Spiele aus allen Stores.</p>

---

## Was es ist

Qube OS ist ein kostenloses Betriebssystem zum Spielen am Fernseher oder Monitor, mit dem Controller in der Hand.
Schaltest du den PC ein, bist du direkt in Qube: deine Bibliothek, Musik, Videos, TV-Apps und Einstellungen,
alles im Vollbild und ohne Maus. Brauchst du einen richtigen Computer, ist auch ein vollständiger Desktop da.

Es basiert auf [Fedora Linux](https://fedoraproject.org) und [Bazzite](https://bazzite.gg): sichere automatische
Updates, Gaming-Treiber und Proton für Windows-Spiele.

## Was du tun kannst

- **Alle Spiele an einem Ort**: Steam, Epic Games, GOG, Amazon Prime Gaming, EA, Ubisoft, Battle.net, Minecraft,
  Emulatoren und Spiele, die du selbst hinzufügst.
- **Du wählst die Stores**: Über den Qube Store installierst du Steam, Heroic, Lutris, Prism Launcher, RetroArch
  und Emulatoren, Kodi, VLC und mehr. Qube erkennt sie und fügt ihre Spiele deiner Bibliothek hinzu.
- **Bei Stores anmelden**: Steam funktioniert mit dem Controller. Für Stores, die Maus und Tastatur brauchen,
  gibt es die Schaltfläche «Am Desktop anmelden»: Der Desktop öffnet sich mit dem Store, du meldest dich an,
  schließt ihn und bist zurück in Qube.
- **Desktop-Modus**: über das Guide-Menü (wenn kein Spiel läuft) oder unter Einstellungen › System. Zurück geht
  es mit «Zurück zu Qube» auf dem Desktop.
- **Controller aller Marken**: Xbox, PlayStation, Switch und andere, per Kabel oder Bluetooth. Tasten lassen sich
  für jedes Spiel einzeln belegen.
- **Treiber werden für dich gewählt**: Qube OS erkennt Grafikkarte, WLAN, Bluetooth und Controller und wählt die
  passenden Treiber.
- **Leistung**: FPS sowie CPU- und GPU-Auslastung beim Spielen und in einem eigenen Tab.
- **TV, Musik und Discs**: TV-Apps, IPTV, Audio-CDs und DVDs.
- **Themes**: Farben, Dashboards, Sounds und Schriften ändern. Auch das Bootmenü übernimmt dein Theme.

## Screenshots

<table>
<tr><td width="50%" align="center"><img src="docs/screenshots/home.jpg" alt="Startseite"><br><sub>Startseite</sub></td><td width="50%" align="center"><img src="docs/screenshots/library.jpg" alt="Bibliothek"><br><sub>Bibliothek</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/game-page.jpg" alt="Spieleseite"><br><sub>Spieleseite</sub></td><td width="50%" align="center"><img src="docs/screenshots/store-games.jpg" alt="Store: Stores und Emulatoren"><br><sub>Store: Stores und Emulatoren</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/store-apps.jpg" alt="Store: TV-Apps"><br><sub>Store: TV-Apps</sub></td><td width="50%" align="center"><img src="docs/screenshots/tv.jpg" alt="TV"><br><sub>TV</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/settings.jpg" alt="Einstellungen"><br><sub>Einstellungen</sub></td><td width="50%" align="center"><img src="docs/screenshots/drivers.jpg" alt="Treiber und Hardware"><br><sub>Treiber und Hardware</sub></td></tr>
</table>

### Der Installer

Die gesamte Installation erfolgt mit dem Controller, von der Sprachauswahl bis zum Neustart.

<table>
<tr><td width="50%" align="center"><img src="docs/screenshots/installer-language.jpg" alt="Sprache"><br><sub>Sprache</sub></td><td width="50%" align="center"><img src="docs/screenshots/installer-controller.jpg" alt="Controller koppeln"><br><sub>Controller koppeln</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/installer-test.jpg" alt="Controller-Test"><br><sub>Controller-Test</sub></td><td width="50%" align="center"><img src="docs/screenshots/installer-terms.jpg" alt="Nutzungsbedingungen"><br><sub>Nutzungsbedingungen</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/installer-hardware.jpg" alt="Hardware und Treiber"><br><sub>Hardware und Treiber</sub></td><td width="50%" align="center"><img src="docs/screenshots/installer-disk.jpg" alt="Neben einem anderen System"><br><sub>Neben einem anderen System</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/installer-summary.jpg" alt="Zusammenfassung"><br><sub>Zusammenfassung</sub></td><td width="50%" align="center"><img src="docs/screenshots/installer-progress.jpg" alt="Installation"><br><sub>Installation</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/installer-done.jpg" alt="Fertig"><br><sub>Fertig</sub></td><td></td></tr>
</table>

## Was du brauchst

- Einen 64-Bit-PC mit UEFI, mindestens 8 GB RAM und einer Festplatte mit mindestens 64 GB (SSD empfohlen).
- Eine Grafikkarte von AMD, Intel oder NVIDIA. Bei NVIDIA wird eine GeForce GTX 750 oder neuer empfohlen.
- Einen USB-Stick mit mindestens 16 GB für die Installation.
- Einen Controller oder Tastatur und Maus.

Dank Proton laufen fast alle Windows-Spiele. Spiele mit Anti-Cheat auf Kernel-Ebene (einige Online-Shooter)
laufen nicht: siehe [areweanticheatyet.com](https://areweanticheatyet.com) oder [ProtonDB](https://www.protondb.com).

## Installation

1. **Lade** die ISO von der Seite [Releases](../../releases) herunter. Es gibt zwei:
   - **vollständig** (ca. 8–10 GB): das System ist bereits enthalten, Installation auch ohne Internet;
   - **leicht** (ca. 4–5 GB): lädt das System während der Installation herunter, Internet erforderlich.
2. **Schreibe sie auf einen USB-Stick** mit [Fedora Media Writer](https://fedoraproject.org/workstation/download)
   oder [Rufus](https://rufus.ie) (wenn Rufus fragt, den DD-Modus wählen). Alle Daten auf dem Stick werden gelöscht.
3. **Starte den PC vom USB-Stick**: Drücke beim Einschalten die Taste für das Bootmenü (meist F12, F11, F8 oder
   Esc, je nach PC) und wähle den Stick.
4. **Folge dem Installer mit dem Controller**: Sprache, Controller (auch Bluetooth), Bedingungen, Internet,
   Treiber, Festplatte (ganze Festplatte oder neben einem anderen System) und dein Name.
5. **Entferne den USB-Stick und starte neu.** Qube OS startet und du schließt die Einrichtung ab: Bildschirm,
   Audio, Bibliothek und Theme. Im Installer verbundene Controller und WLAN-Netze bleiben verbunden.

### Vor der Installation

- **Sichere deine Dateien.** Bei Installation auf der ganzen Festplatte wird alles darauf gelöscht.
- **Neben Windows**: Gib zuerst in Windows Platz frei (Datenträgerverwaltung › Volume verkleinern, mindestens
  64 GB am Ende der Festplatte). Wenn die Festplatte BitLocker nutzt, schalte es vorher aus.
- **Secure Boot**: Qube OS funktioniert mit aktiviertem Secure Boot. Beim ersten Neustart nach der Installation
  erscheint ein blauer Bildschirm (MokManager). Wähle mit der Tastatur «Enroll MOK», dann «Continue», «Yes», gib
  das Passwort `universalblue` ein und wähle «Reboot». Das passiert nur einmal.
- **Xbox-USB-Empfänger**: Verwende im Installer den Controller per Kabel oder Bluetooth. Der Empfänger
  funktioniert im installierten System.

## Häufige Fragen

**Wie wähle ich beim Einschalten zwischen Qube OS und einem anderen System?**
Findet Qube OS ein anderes System auf dem PC, erscheint das Bootmenü von selbst und Qube sagt es dir. Wann es
angezeigt wird, stellst du unter Einstellungen › System › Bootmenü ein (nur mit anderen Systemen, immer oder
nie). Auch ausgeblendet erreichst du es, indem du beim Einschalten Esc gedrückt hältst.

**Wie wird es aktualisiert?**
Von selbst: Updates werden im Hintergrund geladen und beim nächsten Neustart aktiv. Wenn nach einem Update etwas
nicht stimmt, wähle unter Einstellungen › System «Zur vorherigen Version zurückkehren».

**Ich habe die Grafikkarte gewechselt.**
Einstellungen › System › Treiber und Hardware: Qube OS schlägt die passenden Treiber für die neue Karte vor.

**Ein Spiel startet nicht.**
Suche das Spiel auf [ProtonDB](https://www.protondb.com). Oft hilft eine andere Proton-Version, die du mit
ProtonUp-Qt aus dem Qube Store installieren kannst.

**Wie setze ich auf Werkseinstellungen zurück?**
Einstellungen › System › Werkseinstellungen: Qube beginnt wieder mit der Ersteinrichtung. Installierte Spiele
bleiben erhalten.

## Datenschutz

Qube OS hat keine Konten, sammelt keine Daten und zeigt keine Werbung. Es verbindet sich nur für Updates, für die
Apps, die du installierst, für Spielebilder und für das Wetter in deiner Stadt mit dem Internet. Details stehen
in der [Datenschutzerklärung](os/legal/privacy-en.txt) und den [Nutzungsbedingungen](os/legal/termini-en.txt) (auf Englisch).

## Danksagungen

Qube OS basiert auf Fedora Linux, Bazzite und Universal Blue, gamescope, Proton, MangoHud, KDE Plasma und vielen
weiteren freien Projekten: siehe [CREDITS](os/files/usr/share/qube-os/CREDITS). Qube OS ist weder mit diesen
Projekten noch mit den genannten Stores und Herstellern verbunden oder von ihnen unterstützt. Ihre Namen sind
Marken der jeweiligen Inhaber.
