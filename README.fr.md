<p align="center"><img src="docs/logo.svg" width="120" alt=""></p>

<h1 align="center">Qube OS</h1>

<p align="center"><a href="README.md">English</a> · <a href="README.it.md">Italiano</a> · <a href="README.de.md">Deutsch</a> · <b>Français</b> · <a href="README.es.md">Español</a> · <a href="README.pl.md">Polski</a> · <a href="README.ru.md">Русский</a></p>

<p align="center">Le PC de salon qui s'utilise comme une console.<br>
Il démarre directement sur tes jeux, se pilote à la manette et réunit les jeux de toutes les boutiques.</p>

---

## Qu'est-ce que c'est

Qube OS est un système d'exploitation gratuit pour jouer sur la TV ou l'écran, manette en main. Quand tu allumes
le PC, tu arrives directement dans Qube : ta bibliothèque, la musique, les vidéos, les applis TV et les réglages,
tout en plein écran et sans souris. Quand tu as besoin d'un vrai ordinateur, un bureau complet est là aussi.

Il repose sur [Fedora Linux](https://fedoraproject.org) et [Bazzite](https://bazzite.gg) : mises à jour
automatiques et sûres, pilotes pour le jeu et Proton pour les jeux Windows.

## Ce que tu peux faire

- **Tous tes jeux au même endroit** : Steam, Epic Games, GOG, Amazon Prime Gaming, EA, Ubisoft, Battle.net,
  Minecraft, les émulateurs et les jeux que tu ajoutes toi-même.
- **Tu choisis les boutiques** : depuis le Qube Store tu installes Steam, Heroic, Lutris, Prism Launcher,
  RetroArch et les émulateurs, Kodi, VLC et plus. Qube les reconnaît et ajoute leurs jeux à ta bibliothèque.
- **Connexion aux boutiques** : Steam s'utilise à la manette. Pour celles qui demandent clavier et souris, il y a
  le bouton « Se connecter depuis le bureau » : le bureau s'ouvre avec la boutique, tu te connectes, tu la fermes
  et tu reviens dans Qube.
- **Mode bureau** : depuis le menu Guide (quand aucun jeu ne tourne) ou Réglages › Système. Pour revenir, utilise
  « Retour à Qube » sur le bureau.
- **Manettes de toutes marques** : Xbox, PlayStation, Switch et génériques, filaires ou Bluetooth. Tu peux
  réattribuer les boutons jeu par jeu.
- **Pilotes choisis pour toi** : Qube OS détecte la carte graphique, le Wi-Fi, le Bluetooth et les manettes et
  choisit les bons pilotes.
- **Performances** : FPS et utilisation du processeur et de la carte graphique en jeu et dans un onglet dédié.
- **TV, musique et disques** : applis TV, IPTV, CD audio et DVD.
- **Thèmes** : change couleurs, tableaux de bord, sons et polices. Le menu de démarrage suit aussi ton thème.

## Captures d'écran

<table>
<tr><td width="50%" align="center"><img src="docs/screenshots/home.jpg" alt="Accueil"><br><sub>Accueil</sub></td><td width="50%" align="center"><img src="docs/screenshots/library.jpg" alt="Bibliothèque"><br><sub>Bibliothèque</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/game-page.jpg" alt="Page du jeu"><br><sub>Page du jeu</sub></td><td width="50%" align="center"><img src="docs/screenshots/store-games.jpg" alt="Store : boutiques et émulateurs"><br><sub>Store : boutiques et émulateurs</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/store-apps.jpg" alt="Store : applis TV"><br><sub>Store : applis TV</sub></td><td width="50%" align="center"><img src="docs/screenshots/tv.jpg" alt="TV"><br><sub>TV</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/settings.jpg" alt="Réglages"><br><sub>Réglages</sub></td><td width="50%" align="center"><img src="docs/screenshots/drivers.jpg" alt="Pilotes et matériel"><br><sub>Pilotes et matériel</sub></td></tr>
</table>

### L'installateur

Toute l'installation se fait à la manette, du choix de la langue jusqu'au redémarrage final.

<table>
<tr><td width="50%" align="center"><img src="docs/screenshots/installer-language.jpg" alt="Langue"><br><sub>Langue</sub></td><td width="50%" align="center"><img src="docs/screenshots/installer-controller.jpg" alt="Appairage de la manette"><br><sub>Appairage de la manette</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/installer-test.jpg" alt="Test de la manette"><br><sub>Test de la manette</sub></td><td width="50%" align="center"><img src="docs/screenshots/installer-terms.jpg" alt="Conditions d'utilisation"><br><sub>Conditions d'utilisation</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/installer-hardware.jpg" alt="Matériel et pilotes"><br><sub>Matériel et pilotes</sub></td><td width="50%" align="center"><img src="docs/screenshots/installer-disk.jpg" alt="À côté d'un autre système"><br><sub>À côté d'un autre système</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/installer-summary.jpg" alt="Récapitulatif"><br><sub>Récapitulatif</sub></td><td width="50%" align="center"><img src="docs/screenshots/installer-progress.jpg" alt="Installation"><br><sub>Installation</sub></td></tr>
<tr><td width="50%" align="center"><img src="docs/screenshots/installer-done.jpg" alt="Terminé"><br><sub>Terminé</sub></td><td></td></tr>
</table>

## Ce qu'il te faut

- Un PC 64 bits avec démarrage UEFI, au moins 8 Go de RAM et un disque d'au moins 64 Go (SSD recommandé).
- Une carte graphique AMD, Intel ou NVIDIA. Chez NVIDIA, une GeForce GTX 750 ou plus récente est recommandée.
- Une clé USB d'au moins 16 Go pour l'installation.
- Une manette, ou un clavier et une souris.

Presque tous les jeux Windows fonctionnent grâce à Proton. Les jeux avec un anti-triche au niveau du noyau
(certains jeux de tir en ligne) ne fonctionnent pas : vérifie sur [areweanticheatyet.com](https://areweanticheatyet.com)
ou [ProtonDB](https://www.protondb.com).

## Installation

1. **Télécharge** l'ISO depuis la page [Releases](../../releases). Il y en a deux :
   - **complète** (environ 8–10 Go) : le système est déjà dedans, l'installation marche sans Internet ;
   - **légère** (environ 4–5 Go) : elle télécharge le système pendant l'installation, il faut une connexion.
2. **Écris-la sur une clé USB** avec [Fedora Media Writer](https://fedoraproject.org/workstation/download) ou
   [Rufus](https://rufus.ie) (si Rufus le demande, choisis le mode DD). Tout le contenu de la clé sera effacé.
3. **Démarre le PC sur la clé** : à l'allumage, appuie sur la touche du menu de démarrage (souvent F12, F11, F8
   ou Échap, selon le PC) et choisis la clé.
4. **Suis l'installateur à la manette** : langue, manette (Bluetooth aussi), conditions, Internet, pilotes,
   disque (tout le disque ou à côté d'un autre système) et ton nom.
5. **Retire la clé et redémarre.** Qube OS démarre et tu termines la configuration : écran, audio, bibliothèque
   et thème. Les manettes et réseaux Wi-Fi connectés dans l'installateur restent connectés.

### Avant d'installer

- **Sauvegarde tes fichiers.** Si tu installes sur tout le disque, tout ce qu'il contient est effacé.
- **À côté de Windows** : libère d'abord de l'espace depuis Windows (Gestion des disques › Réduire le volume, au
  moins 64 Go à la fin du disque). Si le disque utilise BitLocker, désactive-le avant.
- **Secure Boot** : Qube OS fonctionne avec Secure Boot activé. Au premier redémarrage après l'installation, un
  écran bleu apparaît (MokManager). Au clavier, choisis « Enroll MOK », puis « Continue », « Yes », tape le mot de
  passe `universalblue` et choisis « Reboot ». Cela n'arrive qu'une fois.
- **Récepteur USB Xbox** : dans l'installateur, utilise la manette en filaire ou en Bluetooth. Le récepteur
  fonctionne dans le système installé.

## Questions fréquentes

**Comment choisir entre Qube OS et un autre système à l'allumage ?**
Si Qube OS trouve un autre système sur le PC, le menu de démarrage apparaît tout seul et Qube te le signale. Tu
peux choisir quand l'afficher dans Réglages › Système › Menu de démarrage (seulement avec d'autres systèmes,
toujours ou jamais). Même masqué, tu peux l'afficher en maintenant Échap à l'allumage.

**Comment se fait la mise à jour ?**
Toute seule : les mises à jour se téléchargent en arrière-plan et s'appliquent au redémarrage suivant. Si quelque
chose ne va pas après une mise à jour, choisis « Revenir à la version précédente » dans Réglages › Système.

**J'ai changé de carte graphique.**
Réglages › Système › Pilotes et matériel : Qube OS te propose les bons pilotes pour la nouvelle carte.

**Un jeu ne se lance pas.**
Cherche le jeu sur [ProtonDB](https://www.protondb.com). Souvent une autre version de Proton suffit ; tu peux
l'installer avec ProtonUp-Qt depuis le Qube Store.

**Comment revenir aux réglages d'usine ?**
Réglages › Système › Réinitialisation : Qube recommence à la première configuration. Les jeux installés restent.

## Confidentialité

Qube OS n'a pas de comptes, ne collecte aucune donnée et n'affiche pas de publicité. Il ne se connecte à
Internet que pour les mises à jour, les applis que tu installes, les images des jeux et la météo de la ville que
tu choisis. Les détails sont dans la [politique de confidentialité](os/legal/privacy-en.txt) et les
[conditions d'utilisation](os/legal/termini-en.txt) (en anglais).

## Remerciements

Qube OS repose sur Fedora Linux, Bazzite et Universal Blue, gamescope, Proton, MangoHud, KDE Plasma et de
nombreux autres projets libres : voir [CREDITS](os/files/usr/share/qube-os/CREDITS). Qube OS n'est ni affilié
ni approuvé par ces projets, ni par les boutiques et fabricants cités. Leurs noms sont des marques de leurs
propriétaires respectifs.
