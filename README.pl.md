<p align="center"><img src="docs/logo.svg" width="120" alt=""></p>

<h1 align="center">Qube OS</h1>

<p align="center"><a href="README.md">English</a> · <a href="README.it.md">Italiano</a> · <a href="README.de.md">Deutsch</a> · <a href="README.fr.md">Français</a> · <a href="README.es.md">Español</a> · <b>Polski</b> · <a href="README.ru.md">Русский</a></p>

<p align="center">Komputer do salonu, którego używasz jak konsoli.<br>
Uruchamia się prosto w Twoich grach, obsługujesz go padem i zbiera gry ze wszystkich sklepów.</p>

---

## Co to jest

Qube OS to darmowy system operacyjny do grania na telewizorze lub monitorze, z padem w ręku. Po włączeniu
komputera od razu jesteś w Qube: biblioteka, muzyka, filmy, aplikacje TV i ustawienia, wszystko na pełnym ekranie
i bez myszy. Gdy potrzebujesz prawdziwego komputera, masz też pełny pulpit.

Bazuje na [Fedora Linux](https://fedoraproject.org) i [Bazzite](https://bazzite.gg): bezpieczne automatyczne
aktualizacje, sterowniki do gier i Proton dla gier z Windows.

## Co możesz robić

- **Wszystkie gry w jednym miejscu**: Steam, Epic Games, GOG, Amazon Prime Gaming, EA, Ubisoft, Battle.net,
  Minecraft, emulatory i gry, które dodasz sam.
- **Sam wybierasz sklepy**: ze Sklepu Qube zainstalujesz Steam, Heroic, Lutris, Prism Launcher, RetroArch i
  emulatory, Kodi, VLC i więcej. Qube je rozpoznaje i dodaje ich gry do biblioteki.
- **Logowanie do sklepów**: Steam działa z padem. Dla sklepów, które wymagają myszy i klawiatury, jest przycisk
  «Zaloguj się z pulpitu»: otwiera się pulpit ze sklepem, logujesz się, zamykasz go i wracasz do Qube.
- **Tryb pulpitu**: z menu Guide (gdy nie grasz) lub w Ustawienia › System. Aby wrócić, użyj «Wróć do Qube» na
  pulpicie.
- **Pady wszystkich marek**: Xbox, PlayStation, Switch i inne, przewodowo lub przez Bluetooth. Przyciski możesz
  zmieniać osobno dla każdej gry.
- **Sterowniki dobrane za Ciebie**: Qube OS wykrywa kartę graficzną, Wi-Fi, Bluetooth i pady i wybiera właściwe
  sterowniki.
- **Wydajność**: FPS oraz użycie CPU i GPU podczas gry i w osobnej karcie.
- **TV, muzyka i płyty**: aplikacje TV, IPTV, płyty CD audio i DVD.
- **Motywy**: zmieniaj kolory, pulpity, dźwięki i czcionki. Menu startowe też dopasowuje się do motywu.

## Zrzuty ekranu

<table>
<tr><td width="50%" align="center"><img src="docs/screenshots/home.jpg" alt="Ekran główny"><br><sub>Ekran główny</sub></td><td width="50%" align="center"><img src="docs/screenshots/library.jpg" alt="Biblioteka"><br><sub>Biblioteka</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/game-page.jpg" alt="Strona gry"><br><sub>Strona gry</sub></td><td width="50%" align="center"><img src="docs/screenshots/store-games.jpg" alt="Sklep: sklepy i emulatory"><br><sub>Sklep: sklepy i emulatory</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/store-apps.jpg" alt="Sklep: aplikacje TV"><br><sub>Sklep: aplikacje TV</sub></td><td width="50%" align="center"><img src="docs/screenshots/tv.jpg" alt="TV"><br><sub>TV</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/settings.jpg" alt="Ustawienia"><br><sub>Ustawienia</sub></td><td width="50%" align="center"><img src="docs/screenshots/drivers.jpg" alt="Sterowniki i sprzęt"><br><sub>Sterowniki i sprzęt</sub></td></tr>
</table>

### Instalator

Całą instalację przechodzisz padem, od wyboru języka po końcowy restart.

<table>
<tr><td width="50%" align="center"><img src="docs/screenshots/installer-language.jpg" alt="Język"><br><sub>Język</sub></td><td width="50%" align="center"><img src="docs/screenshots/installer-controller.jpg" alt="Parowanie pada"><br><sub>Parowanie pada</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/installer-test.jpg" alt="Test pada"><br><sub>Test pada</sub></td><td width="50%" align="center"><img src="docs/screenshots/installer-terms.jpg" alt="Warunki korzystania"><br><sub>Warunki korzystania</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/installer-hardware.jpg" alt="Sprzęt i sterowniki"><br><sub>Sprzęt i sterowniki</sub></td><td width="50%" align="center"><img src="docs/screenshots/installer-disk.jpg" alt="Obok innego systemu"><br><sub>Obok innego systemu</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/installer-summary.jpg" alt="Podsumowanie"><br><sub>Podsumowanie</sub></td><td width="50%" align="center"><img src="docs/screenshots/installer-progress.jpg" alt="Instalacja"><br><sub>Instalacja</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/installer-done.jpg" alt="Gotowe"><br><sub>Gotowe</sub></td><td></td></tr>
</table>

## Czego potrzebujesz

- 64-bitowego komputera z UEFI, co najmniej 8 GB RAM i dysku o pojemności co najmniej 64 GB (zalecany SSD).
- Karty graficznej AMD, Intel lub NVIDIA. W przypadku NVIDIA zalecana jest GeForce GTX 750 lub nowsza.
- Pendrive'a USB o pojemności co najmniej 16 GB do instalacji.
- Pada albo klawiatury i myszy.

Dzięki Protonowi działa prawie każda gra z Windows. Nie działają gry z anti-cheatem na poziomie jądra (niektóre
strzelanki online): sprawdź na [areweanticheatyet.com](https://areweanticheatyet.com) lub
[ProtonDB](https://www.protondb.com).

## Instalacja

1. **Pobierz** obraz ISO ze strony [Releases](../../releases). Są dwa:
   - **pełny** (ok. 8–10 GB): system jest już w środku, instalacja działa bez Internetu;
   - **lekki** (ok. 4–5 GB): pobiera system podczas instalacji, potrzebne jest połączenie.
2. **Zapisz go na pendrive'ie** za pomocą [Fedora Media Writer](https://fedoraproject.org/workstation/download)
   lub [Rufus](https://rufus.ie) (jeśli Rufus zapyta, wybierz tryb DD). Cała zawartość pendrive'a zostanie usunięta.
3. **Uruchom komputer z pendrive'a**: przy włączaniu naciśnij klawisz menu startowego (zwykle F12, F11, F8 lub
   Esc, zależnie od komputera) i wybierz pendrive.
4. **Przejdź instalator padem**: język, pad (również Bluetooth), warunki, Internet, sterowniki, dysk (cały dysk
   lub obok innego systemu) i Twoje imię.
5. **Wyjmij pendrive i uruchom ponownie.** Qube OS się uruchamia, a Ty kończysz konfigurację: ekran, dźwięk,
   biblioteka i motyw. Pady i sieci Wi-Fi połączone w instalatorze pozostają połączone.

### Przed instalacją

- **Zrób kopię swoich plików.** Przy instalacji na całym dysku wszystko, co na nim jest, zostanie usunięte.
- **Obok Windows**: najpierw zwolnij miejsce w Windows (Zarządzanie dyskami › Zmniejsz wolumin, co najmniej 64 GB
  na końcu dysku). Jeśli dysk używa BitLockera, najpierw go wyłącz.
- **Secure Boot**: Qube OS działa z włączonym Secure Boot. Przy pierwszym restarcie po instalacji pojawi się
  niebieski ekran (MokManager). Klawiaturą wybierz «Enroll MOK», potem «Continue», «Yes», wpisz hasło
  `universalblue` i wybierz «Reboot». Dzieje się to tylko raz.
- **Odbiornik USB Xbox**: w instalatorze użyj pada przewodowo lub przez Bluetooth. Odbiornik działa w
  zainstalowanym systemie.

## Najczęstsze pytania

**Jak wybrać przy włączaniu między Qube OS a innym systemem?**
Jeśli Qube OS znajdzie na komputerze inny system, menu startowe pojawi się samo, a Qube Cię o tym poinformuje.
Kiedy ma się pokazywać, ustawisz w Ustawienia › System › Menu startowe (tylko z innymi systemami, zawsze lub
nigdy). Nawet ukryte możesz wywołać, przytrzymując Esc przy włączaniu.

**Jak się aktualizuje?**
Samo: aktualizacje pobierają się w tle i działają od następnego restartu. Jeśli po aktualizacji coś nie działa,
wybierz «Wróć do poprzedniej wersji» w Ustawienia › System.

**Zmieniłem kartę graficzną.**
Ustawienia › System › Sterowniki i sprzęt: Qube OS zaproponuje właściwe sterowniki dla nowej karty.

**Gra się nie uruchamia.**
Wyszukaj grę na [ProtonDB](https://www.protondb.com). Często wystarczy inna wersja Protona, którą zainstalujesz
przez ProtonUp-Qt ze Sklepu Qube.

**Jak przywrócić ustawienia fabryczne?**
Ustawienia › System › Przywracanie ustawień fabrycznych: Qube zaczyna od pierwszej konfiguracji. Zainstalowane
gry zostają.

## Prywatność

Qube OS nie ma kont, nie zbiera danych i nie wyświetla reklam. Łączy się z Internetem tylko po aktualizacje, po
aplikacje, które instalujesz, po grafiki gier i po pogodę dla wybranego miasta. Szczegóły są w
[informacji o prywatności](os/legal/privacy-en.txt) i [warunkach korzystania](os/legal/termini-en.txt) (po angielsku).

## Podziękowania

Qube OS powstał na bazie Fedora Linux, Bazzite i Universal Blue, gamescope, Proton, MangoHud, KDE Plasma i wielu
innych wolnych projektów: zobacz [CREDITS](os/files/usr/share/qube-os/CREDITS). Qube OS nie jest powiązany z tymi
projektami ani z wymienionymi sklepami i producentami, ani przez nich wspierany. Ich nazwy są znakami towarowymi
odpowiednich właścicieli.
