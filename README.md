<p align="center"><img src="docs/logo.svg" width="120" alt=""></p>

<h1 align="center">Qube OS</h1>

<p align="center"><b>English</b> · <a href="README.it.md">Italiano</a> · <a href="README.de.md">Deutsch</a> · <a href="README.fr.md">Français</a> · <a href="README.es.md">Español</a> · <a href="README.pl.md">Polski</a> · <a href="README.ru.md">Русский</a></p>

<p align="center">The living-room PC that works like a console.<br>
It boots straight into your games, runs on a controller and brings together games from every store.</p>

---

## What it is

Qube OS is a free operating system for gaming on your TV or monitor with a controller in your hands. Turn on the
PC and you are in Qube: your library, music, videos, TV apps and settings, all fullscreen and with no mouse
needed. When you need a real computer, a full desktop is there too.

It is built on [Fedora Linux](https://fedoraproject.org) and [Bazzite](https://bazzite.gg): safe automatic
updates, gaming drivers and Proton for Windows games.

## What you can do

- **All your games in one place**: Steam, Epic Games, GOG, Amazon Prime Gaming, EA, Ubisoft, Battle.net,
  Minecraft, emulators and the games you add yourself.
- **You choose the stores**: from the Qube Store you can install Steam, Heroic, Lutris, Prism Launcher,
  RetroArch and emulators, Kodi, VLC and more. Qube recognizes them and adds their games to your library.
- **Signing in to stores**: Steam works with a controller. For stores that need a mouse and keyboard there is a
  «Sign in from desktop» button: the desktop opens with the store, you sign in, close it and you are back in Qube.
- **Desktop mode**: from the Guide (when you are not playing) or from Settings › System. To go back, use
  «Return to Qube» on the desktop.
- **Controllers of every brand**: Xbox, PlayStation, Switch and generic ones, wired or Bluetooth. You can remap
  buttons game by game.
- **Drivers chosen for you**: Qube OS detects your graphics card, Wi-Fi, Bluetooth and controllers and picks the
  right drivers.
- **Performance**: FPS and CPU/GPU usage while playing and in a dedicated tab.
- **TV, music and discs**: TV apps, IPTV, audio CDs and DVDs.
- **Themes**: change colors, dashboards, sounds and fonts. The boot menu follows your theme too.

## Screenshots

<table>
<tr><td width="50%" align="center"><img src="docs/screenshots/home.jpg" alt="Home"><br><sub>Home</sub></td><td width="50%" align="center"><img src="docs/screenshots/library.jpg" alt="Library"><br><sub>Library</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/game-page.jpg" alt="Game page"><br><sub>Game page</sub></td><td width="50%" align="center"><img src="docs/screenshots/store-games.jpg" alt="Store: stores and emulators"><br><sub>Store: stores and emulators</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/store-apps.jpg" alt="Store: TV apps"><br><sub>Store: TV apps</sub></td><td width="50%" align="center"><img src="docs/screenshots/tv.jpg" alt="TV"><br><sub>TV</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/settings.jpg" alt="Settings"><br><sub>Settings</sub></td><td width="50%" align="center"><img src="docs/screenshots/drivers.jpg" alt="Drivers and hardware"><br><sub>Drivers and hardware</sub></td></tr>
</table>

### The installer

The whole installation is done with a controller, from choosing the language to the final restart.

<table>
<tr><td width="50%" align="center"><img src="docs/screenshots/installer-language.jpg" alt="Language"><br><sub>Language</sub></td><td width="50%" align="center"><img src="docs/screenshots/installer-controller.jpg" alt="Controller pairing"><br><sub>Controller pairing</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/installer-test.jpg" alt="Controller test"><br><sub>Controller test</sub></td><td width="50%" align="center"><img src="docs/screenshots/installer-terms.jpg" alt="Terms of service"><br><sub>Terms of service</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/installer-hardware.jpg" alt="Hardware and drivers"><br><sub>Hardware and drivers</sub></td><td width="50%" align="center"><img src="docs/screenshots/installer-disk.jpg" alt="Next to another system"><br><sub>Next to another system</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/installer-summary.jpg" alt="Summary"><br><sub>Summary</sub></td><td width="50%" align="center"><img src="docs/screenshots/installer-progress.jpg" alt="Installing"><br><sub>Installing</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/installer-done.jpg" alt="Done"><br><sub>Done</sub></td><td></td></tr>
</table>

## What you need

- A 64-bit PC with UEFI boot, at least 8 GB of RAM and a disk of at least 64 GB (an SSD is recommended).
- An AMD, Intel or NVIDIA graphics card. For NVIDIA, the GeForce GTX 750 or newer is recommended.
- A USB stick of at least 16 GB for installation.
- A controller, or a keyboard and mouse.

Almost all Windows games work thanks to Proton. Games with kernel-level anti-cheat (some online shooters) do
not: check [areweanticheatyet.com](https://areweanticheatyet.com) or [ProtonDB](https://www.protondb.com).

## Installation

1. **Download** the ISO from the [Releases](../../releases) page. There are two:
   - **full** (about 8–10 GB): the system is already inside, so you can install without Internet;
   - **light** (about 4–5 GB): it downloads the system during installation, so you need a connection.
2. **Write it to a USB stick** with [Fedora Media Writer](https://fedoraproject.org/workstation/download) or
   [Rufus](https://rufus.ie) (if Rufus asks, choose DD mode). Everything on the stick will be erased.
3. **Boot the PC from the USB stick**: at power-on press the boot menu key (usually F12, F11, F8 or Esc,
   depending on the PC) and choose the stick.
4. **Follow the installer with your controller**: language, controller (Bluetooth too), terms, Internet,
   drivers, disk (the whole disk or next to another system) and your name.
5. **Remove the USB stick and restart.** Qube OS starts and you finish setting it up: screen, audio, library and
   theme. Controllers and Wi-Fi networks connected in the installer stay connected.

### Before you install

- **Back up your files.** If you install on the whole disk, everything on it is erased.
- **Next to Windows**: first free up space from Windows (Disk Management › Shrink Volume, at least 64 GB at the
  end of the disk). If the disk uses BitLocker, turn it off first.
- **Secure Boot**: Qube OS works with Secure Boot on. On the first restart after installation a blue screen
  appears (MokManager). With the keyboard choose «Enroll MOK», then «Continue», «Yes», type the password
  `universalblue` and choose «Reboot». It only happens once.
- **Xbox USB receiver**: in the installer use the controller wired or over Bluetooth. The receiver works in the
  installed system.

## FAQ

**How do I choose between Qube OS and another system at power-on?**
If Qube OS finds another system on the PC, the boot menu appears on its own and Qube tells you. You can choose
when to show it in Settings › System › Boot menu (only with other systems, always or never). Even when it is
hidden you can see it by holding Esc at power-on.

**How does it update?**
By itself: updates download in the background and apply at the next restart. If something goes wrong after an
update, choose «Go back to the previous version» in Settings › System.

**I changed my graphics card.**
Settings › System › Drivers and hardware: Qube OS suggests the right drivers for the new card.

**A game doesn't start.**
Look the game up on [ProtonDB](https://www.protondb.com). Often another Proton version is enough; you can
install one with ProtonUp-Qt from the Qube Store.

**How do I reset to factory settings?**
Settings › System › Factory reset: Qube starts again from the first setup. Installed games stay.

## Privacy

Qube OS has no accounts, collects no data and shows no ads. It only connects to the Internet for updates, for
the apps you install, for game artwork and for the weather in the city you choose. Details are in the
[privacy notice](os/legal/privacy-en.txt) and the [terms of service](os/legal/termini-en.txt).

## Credits

Qube OS is built on Fedora Linux, Bazzite and Universal Blue, gamescope, Proton, MangoHud, KDE Plasma and many
other free projects: see [CREDITS](os/files/usr/share/qube-os/CREDITS). Qube OS is not affiliated with or
endorsed by these projects or by the stores and manufacturers mentioned. Their names are trademarks of their
respective owners.
