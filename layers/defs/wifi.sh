# Wi-Fi: firmware for the common chips plus the connection service.
COMPONENTS_NOTE="non-free-firmware"
PACKAGES="iwd iw firmware-iwlwifi firmware-atheros firmware-realtek firmware-brcm80211 firmware-misc-nonfree"
ENABLE="iwd.service"
CHECK='test -x /usr/libexec/iwd && test -d /lib/firmware/mediatek && systemctl is-enabled -q iwd'
