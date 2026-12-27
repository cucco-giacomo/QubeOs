#!/usr/bin/bash
# Costruzione dell'immagine di Qube OS (eseguito dal Containerfile).
set -euxo pipefail

# --- pacchetti -----------------------------------------------------------------------------------------
# Python e librerie di Qube (dove Fedora le ha), gli strumenti che Qube usa per il sistema.
# Bazzite ha già versioni sue di alcuni pacchetti (mangohud, bluez, gamescope…): se uno va in conflitto
# o non esiste si salta quello solo, gli altri si installano lo stesso
PKGS="python3-pyside6 python3-xlib python3-evdev python3-mutagen python3-numpy python3-soundfile python3-certifi \
    mangohud umu-launcher flatpak NetworkManager bluez-tools util-linux pipewire-utils pulseaudio-utils \
    os-prober grub2-tools grub2-tools-extra cd-paranoia udisks2 jq pciutils usbutils zenity mokutil openssl \
    google-noto-sans-fonts rsms-inter-fonts"
dnf5 -y install --skip-unavailable $PKGS || for p in $PKGS; do
    rpm -q --whatprovides "$p" >/dev/null 2>&1 || dnf5 -y install --skip-unavailable "$p" || echo "saltato: $p"
done
# senza questi Qube non parte: se mancano la costruzione si ferma qui
rpm -q python3-pyside6 python3-xlib python3-evdev
command -v mangohud >/dev/null
# libvlc per i DVD e l'IPTV (RPM Fusion o negativo17, già attivi in Bazzite)
rpm -q vlc-libs || dnf5 -y install vlc-libs

# pygame-ce e python-vlc non sono pacchetti di Fedora: un ambiente Python di Qube che vede anche quelli di sistema
python3 -m venv --system-site-packages /usr/lib/qube/python
/usr/lib/qube/python/bin/pip install --no-cache-dir "pygame-ce>=2.5" "python-vlc>=3.0"

# --- schermata di avvio (Plymouth): il cubo di Qube al posto del logo di Bazzite -----------------------
dnf5 -y install --skip-unavailable plymouth-plugin-script
plymouth-set-default-theme qube
# il tema finisce dentro l'initramfs: va rigenerato per il kernel dell'immagine
kver=$(find /usr/lib/modules -maxdepth 1 -mindepth 1 -type d -printf '%f\n' | head -1)
DRACUT_NO_XATTR=1 dracut --no-hostonly --kver "$kver" --reproducible --zstd -v --add ostree -f "/usr/lib/modules/$kver/initramfs.img"

# --- Qube ---------------------------------------------------------------------------------------------
python3 -m compileall -q /usr/share/qube/app/src || true
chmod 0755 /usr/bin/qube* /usr/libexec/qube/*

# --- identità del sistema -----------------------------------------------------------------------------
# Nome e versione di Qube OS; il riconoscimento a Bazzite / Universal Blue resta in /usr/share/qube-os/CREDITS.
sed -i \
    -e "s|^NAME=.*|NAME=\"${OS_NAME}\"|" \
    -e "s|^PRETTY_NAME=.*|PRETTY_NAME=\"${OS_NAME} ${OS_VERSION}\"|" \
    -e "s|^VARIANT=.*|VARIANT=\"${VARIANT}\"|" \
    -e "s|^VARIANT_ID=.*|VARIANT_ID=${VARIANT}|" \
    -e "s|^DEFAULT_HOSTNAME=.*|DEFAULT_HOSTNAME=\"qube\"|" \
    /usr/lib/os-release
grep -q '^QUBE_OS_VERSION=' /usr/lib/os-release || echo "QUBE_OS_VERSION=${OS_VERSION}" >>/usr/lib/os-release
echo "${VARIANT}" >/usr/share/qube-os/variant
echo "${REGISTRY}" >/usr/share/qube-os/registry

# aggiornamenti dalla nostra immagine, non da quella di Bazzite (bootc switch lo segna al primo avvio)
mkdir -p /usr/share/ublue-os
cat >/usr/share/qube-os/image-info.json <<JSON
{"image-name": "${VARIANT}", "image-ref": "ostree-image-signed:docker://${REGISTRY}/${VARIANT}", "image-tag": "stable"}
JSON

# --- servizi ------------------------------------------------------------------------------------------
systemctl enable qube-firstboot.service qube-bootcheck.service qube-variant.service bluetooth.service \
    NetworkManager.service
systemctl enable bootc-fetch-apply-updates.timer || true
# la schermata di benvenuto e gli avvii automatici di Bazzite non servono: c'è Qube
for s in bazzite-portal.service yafti.service ublue-user-setup.service; do
    systemctl --global disable "$s" 2>/dev/null || true
done
rm -f /etc/skel/.config/autostart/steam*.desktop /etc/xdg/autostart/bazzite-portal*.desktop \
    /etc/xdg/autostart/yafti*.desktop 2>/dev/null || true

# Flathub per lo Store di Qube (installazioni per l'utente)
mkdir -p /etc/flatpak/remotes.d
curl --retry 3 -fsSLo /etc/flatpak/remotes.d/flathub.flatpakrepo https://dl.flathub.org/repo/flathub.flatpakrepo

# GRUB: tema di serie di Qube (lo rigenera qube-boot-theme con i colori dell'utente)
QT_QPA_PLATFORM=offscreen /usr/libexec/qube/qube-boot render --out /usr/share/qube-os/grub-theme || true

dnf5 clean all
rm -rf /var/cache/* /var/log/* /tmp/* || true
