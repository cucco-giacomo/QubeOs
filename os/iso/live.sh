#!/usr/bin/bash
# Prepara l'immagine live (eseguito dal Containerfile della ISO). Ricalca l'esempio Bazzite di Titanoboa.
set -euxo pipefail
mkdir -p "$(realpath /root)"
mount -o remount,rw /proc/sys || true

# 1. l'immagine da installare: nella ISO completa è già dentro (si installa senza rete); nella ISO leggera
#    si scarica durante l'installazione
echo "$IMAGE" >/usr/share/qube-os/live-image
if [ "${EMBED:-1}" = "1" ]; then
    podman pull "$IMAGE"
else
    touch /usr/share/qube-os/netinstall
fi

# 2. kernel di Fedora firmato (con Secure Boot acceso il kernel di Bazzite non parte finché non si registra la
#    chiave; nell'installer bastano i driver del kernel standard: Bluetooth, xpad, hid-playstation,
#    hid-nintendo, hid-microsoft. Il ricevitore USB Xbox (xone) arriva col sistema installato.)
kernel_pkgs=(kernel kernel-core kernel-devel kernel-devel-matched kernel-modules kernel-modules-core kernel-modules-extra)
dnf5 -y versionlock delete "${kernel_pkgs[@]}" || true
dnf5 --setopt=protect_running_kernel=False -y remove "${kernel_pkgs[@]}" || true
(cd /usr/lib/modules && rm -rf -- ./*)
dnf5 -y --repo fedora,updates --setopt=tsflags=noscripts install kernel kernel-core kernel-modules kernel-modules-extra
kernel=$(find /usr/lib/modules -maxdepth 1 -type d -printf '%P\n' | grep .)
depmod "$kernel"
dnf5 install -y nvidia-gpu-firmware linux-firmware || true

# 3. initramfs live
dnf5 install -y dracut-live
DRACUT_NO_XATTR=1 dracut -v --force --zstd --reproducible --no-hostonly \
    --add "dmsquash-live dmsquash-live-autooverlay" "/usr/lib/modules/${kernel}/initramfs.img" "${kernel}"

# 4. utente della ISO: entra da solo nella sessione dell'installer; qube-install e os-prober senza password
# nei sistemi atomici i gruppi di sistema stanno in /usr/lib/group, ma useradd guarda solo /etc/group
for g in wheel input video audio; do
    grep -q "^$g:" /etc/group || grep "^$g:" /usr/lib/group >>/etc/group || groupadd -r "$g"
done
useradd -m -G wheel,input,video,audio -c "Qube OS Live" liveuser
passwd -d liveuser
cat >/etc/sudoers.d/qube-live <<'SUDO'
liveuser ALL=(root) NOPASSWD: /usr/libexec/qube/qube-install, /usr/bin/os-prober, /usr/sbin/os-prober
SUDO
chmod 0440 /etc/sudoers.d/qube-live
cat >/usr/share/wayland-sessions/qube-installer.desktop <<'DESK'
[Desktop Entry]
Name=Installa Qube OS
Exec=/usr/bin/qube-session --installer
Type=Application
DesktopNames=gamescope
DESK
cat >/etc/sddm.conf.d/zz-qube-live.conf <<'SDDM'
[Autologin]
User=liveuser
Session=qube-installer.desktop
Relogin=true
SDDM
# polkit: nella ISO tutto consentito all'utente della ISO (bluetooth, rete)
cat >/etc/polkit-1/rules.d/49-qube-live.rules <<'RULES'
polkit.addRule(function(action, subject) { if (subject.user == "liveuser") return polkit.Result.YES; });
RULES

# 5. nella ISO niente primo avvio, aggiornamenti o controlli del menu d'avvio
systemctl disable qube-firstboot.service qube-bootcheck.service qube-variant.service \
    bootc-fetch-apply-updates.timer rpm-ostreed-automatic.timer uupd.timer 2>/dev/null || true

# 6. quello che serve a Titanoboa per fare la ISO
dnf5 install -y grub2-efi-x64-cdboot xorriso isomd5sum
mkdir -p /boot/efi
cp -av /usr/lib/efi/*/*/EFI /boot/efi/
cp -v /boot/efi/EFI/fedora/grubx64.efi /boot/efi/EFI/BOOT/fbx64.efi || true
rm -f /etc/localtime
systemd-firstboot --timezone UTC
rm -rf /var/tmp || :
mkdir -p /var/tmp
cat >/etc/systemd/system/var-tmp.mount <<'UNIT'
[Unit]
Description=tmpfs più grande per /var/tmp nella ISO live

[Mount]
What=tmpfs
Where=/var/tmp
Type=tmpfs
Options=size=50%%,nr_inodes=1m

[Install]
WantedBy=local-fs.target
UNIT
systemctl enable var-tmp.mount
mkdir -p /usr/lib/bootc-image-builder
cp /tmp/iso.yaml /usr/lib/bootc-image-builder/iso.yaml
dnf5 clean all
