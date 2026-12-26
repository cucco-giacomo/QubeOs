<p align="center"><img src="docs/logo.svg" width="120" alt=""></p>

<h1 align="center">Qube OS</h1>

<p align="center"><a href="README.md">English</a> · <a href="README.it.md">Italiano</a> · <a href="README.de.md">Deutsch</a> · <a href="README.fr.md">Français</a> · <b>Español</b> · <a href="README.pl.md">Polski</a> · <a href="README.ru.md">Русский</a></p>

<p align="center">El PC del salón que se usa como una consola.<br>
Arranca directamente en tus juegos, se maneja con el mando y reúne los juegos de todas las tiendas.</p>

---

## Qué es

Qube OS es un sistema operativo gratuito para jugar en la tele o en el monitor, con el mando en la mano. Al
encender el PC entras directamente en Qube: tu biblioteca, música, vídeos, apps de TV y ajustes, todo a pantalla
completa y sin ratón. Cuando necesitas un ordenador de verdad, también tienes un escritorio completo.

Está basado en [Fedora Linux](https://fedoraproject.org) y [Bazzite](https://bazzite.gg): actualizaciones
automáticas y seguras, controladores para juegos y Proton para los juegos de Windows.

## Qué puedes hacer

- **Todos tus juegos en un solo lugar**: Steam, Epic Games, GOG, Amazon Prime Gaming, EA, Ubisoft, Battle.net,
  Minecraft, emuladores y los juegos que añadas tú.
- **Tú eliges las tiendas**: desde la Qube Store instalas Steam, Heroic, Lutris, Prism Launcher, RetroArch y
  emuladores, Kodi, VLC y más. Qube los reconoce y añade sus juegos a tu biblioteca.
- **Iniciar sesión en las tiendas**: Steam funciona con el mando. Para las que piden teclado y ratón está el botón
  «Iniciar sesión desde el escritorio»: se abre el escritorio con la tienda, inicias sesión, la cierras y vuelves a Qube.
- **Modo escritorio**: desde la Guía (cuando no estás jugando) o en Ajustes › Sistema. Para volver, usa
  «Volver a Qube» en el escritorio.
- **Mandos de todas las marcas**: Xbox, PlayStation, Switch y genéricos, con cable o Bluetooth. Puedes cambiar
  los botones juego por juego.
- **Controladores elegidos por ti**: Qube OS detecta la tarjeta gráfica, el Wi-Fi, el Bluetooth y los mandos y
  elige los controladores adecuados.
- **Rendimiento**: FPS y uso de CPU y GPU mientras juegas y en una pestaña propia.
- **TV, música y discos**: apps de TV, IPTV, CD de audio y DVD.
- **Temas**: cambia colores, paneles, sonidos y fuentes. El menú de arranque también sigue tu tema.

## Capturas de pantalla

<table>
<tr><td width="50%" align="center"><img src="docs/screenshots/home.jpg" alt="Inicio"><br><sub>Inicio</sub></td><td width="50%" align="center"><img src="docs/screenshots/library.jpg" alt="Biblioteca"><br><sub>Biblioteca</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/game-page.jpg" alt="Página del juego"><br><sub>Página del juego</sub></td><td width="50%" align="center"><img src="docs/screenshots/store-games.jpg" alt="Store: tiendas y emuladores"><br><sub>Store: tiendas y emuladores</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/store-apps.jpg" alt="Store: apps de TV"><br><sub>Store: apps de TV</sub></td><td width="50%" align="center"><img src="docs/screenshots/tv.jpg" alt="TV"><br><sub>TV</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/settings.jpg" alt="Ajustes"><br><sub>Ajustes</sub></td><td width="50%" align="center"><img src="docs/screenshots/drivers.jpg" alt="Controladores y hardware"><br><sub>Controladores y hardware</sub></td></tr>
</table>

### El instalador

Toda la instalación se hace con el mando, desde elegir el idioma hasta el reinicio final.

<table>
<tr><td width="50%" align="center"><img src="docs/screenshots/installer-language.jpg" alt="Idioma"><br><sub>Idioma</sub></td><td width="50%" align="center"><img src="docs/screenshots/installer-controller.jpg" alt="Emparejar el mando"><br><sub>Emparejar el mando</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/installer-test.jpg" alt="Prueba del mando"><br><sub>Prueba del mando</sub></td><td width="50%" align="center"><img src="docs/screenshots/installer-terms.jpg" alt="Condiciones de servicio"><br><sub>Condiciones de servicio</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/installer-hardware.jpg" alt="Hardware y controladores"><br><sub>Hardware y controladores</sub></td><td width="50%" align="center"><img src="docs/screenshots/installer-disk.jpg" alt="Junto a otro sistema"><br><sub>Junto a otro sistema</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/installer-summary.jpg" alt="Resumen"><br><sub>Resumen</sub></td><td width="50%" align="center"><img src="docs/screenshots/installer-progress.jpg" alt="Instalando"><br><sub>Instalando</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/installer-done.jpg" alt="Listo"><br><sub>Listo</sub></td><td></td></tr>
</table>

## Qué necesitas

- Un PC de 64 bits con arranque UEFI, al menos 8 GB de RAM y un disco de al menos 64 GB (se recomienda SSD).
- Una tarjeta gráfica AMD, Intel o NVIDIA. En NVIDIA se recomienda una GeForce GTX 750 o posterior.
- Un pendrive USB de al menos 16 GB para la instalación.
- Un mando, o teclado y ratón.

Casi todos los juegos de Windows funcionan gracias a Proton. Los juegos con antitrampas a nivel de kernel
(algunos shooters online) no: consulta [areweanticheatyet.com](https://areweanticheatyet.com) o
[ProtonDB](https://www.protondb.com).

## Instalación

1. **Descarga** la ISO desde la página [Releases](../../releases). Hay dos:
   - **completa** (unos 8–10 GB): ya incluye el sistema, se instala sin Internet;
   - **ligera** (unos 4–5 GB): descarga el sistema durante la instalación, necesitas conexión.
2. **Grábala en un pendrive** con [Fedora Media Writer](https://fedoraproject.org/workstation/download) o
   [Rufus](https://rufus.ie) (si Rufus lo pregunta, elige el modo DD). Se borrará todo el contenido del pendrive.
3. **Arranca el PC desde el pendrive**: al encenderlo pulsa la tecla del menú de arranque (normalmente F12, F11,
   F8 o Esc, según el PC) y elige el pendrive.
4. **Sigue el instalador con el mando**: idioma, mando (también Bluetooth), condiciones, Internet,
   controladores, disco (todo el disco o junto a otro sistema) y tu nombre.
5. **Quita el pendrive y reinicia.** Qube OS arranca y terminas de configurarlo: pantalla, audio, biblioteca y
   tema. Los mandos y redes Wi-Fi conectados en el instalador siguen conectados.

### Antes de instalar

- **Haz una copia de tus archivos.** Si instalas en todo el disco, se borra todo lo que contiene.
- **Junto a Windows**: primero libera espacio desde Windows (Administración de discos › Reducir volumen, al menos
  64 GB al final del disco). Si el disco usa BitLocker, desactívalo antes.
- **Secure Boot**: Qube OS funciona con Secure Boot activado. En el primer reinicio tras la instalación aparece
  una pantalla azul (MokManager). Con el teclado elige «Enroll MOK», luego «Continue», «Yes», escribe la
  contraseña `universalblue` y elige «Reboot». Solo pasa una vez.
- **Receptor USB de Xbox**: en el instalador usa el mando con cable o por Bluetooth. El receptor funciona en el
  sistema instalado.

## Preguntas frecuentes

**¿Cómo elijo entre Qube OS y otro sistema al encender?**
Si Qube OS encuentra otro sistema en el PC, el menú de arranque aparece solo y Qube te avisa. Puedes elegir
cuándo mostrarlo en Ajustes › Sistema › Menú de arranque (solo con otros sistemas, siempre o nunca). Aunque esté
oculto, puedes verlo manteniendo pulsada Esc al encender.

**¿Cómo se actualiza?**
Solo: las actualizaciones se descargan en segundo plano y se aplican en el siguiente reinicio. Si algo va mal
tras una actualización, elige «Volver a la versión anterior» en Ajustes › Sistema.

**He cambiado de tarjeta gráfica.**
Ajustes › Sistema › Controladores y hardware: Qube OS te propone los controladores adecuados para la nueva tarjeta.

**Un juego no arranca.**
Busca el juego en [ProtonDB](https://www.protondb.com). A menudo basta con otra versión de Proton, que puedes
instalar con ProtonUp-Qt desde la Qube Store.

**¿Cómo vuelvo a los ajustes de fábrica?**
Ajustes › Sistema › Restablecer: Qube empieza de nuevo desde la primera configuración. Los juegos instalados se
mantienen.

## Privacidad

Qube OS no tiene cuentas, no recoge datos y no muestra publicidad. Solo se conecta a Internet para las
actualizaciones, las apps que instalas, las imágenes de los juegos y el tiempo de la ciudad que elijas. Los
detalles están en el [aviso de privacidad](os/legal/privacy-en.txt) y las
[condiciones de servicio](os/legal/termini-en.txt) (en inglés).

## Créditos

Qube OS se basa en Fedora Linux, Bazzite y Universal Blue, gamescope, Proton, MangoHud, KDE Plasma y muchos otros
proyectos libres: consulta [CREDITS](os/files/usr/share/qube-os/CREDITS). Qube OS no está afiliado ni respaldado
por estos proyectos ni por las tiendas y fabricantes mencionados. Sus nombres son marcas de sus respectivos
propietarios.
