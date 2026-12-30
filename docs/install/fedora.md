# Linkwise Modem Preview for Fedora

Linkwise provides a two-way software modem, station diagnostics, and local
modem simulations. See Station Setup for audio routing and transmit settings.

The current project installer includes [optional encrypted chat](encrypted-chat.md)
for private, software-only tests. Installation leaves chat unencrypted
by default. Use `linkwise pki capabilities` to check your installed
build before enrolling disposable test identities. Older packages
may lack the experimental feature.

The tagged `v0.1.1-preview` predates [guided setup](encrypted-chat.md#guided-setup).
On builds with `linkwise pki setup --help`, run `linkwise pki setup demo`
as your regular user to test encrypted text and signed receipts in memory.
Use `linkwise pki setup` to prepare a separate station request.

## Install or update

Run `uname -m` to find your architecture. In the directory where you
downloaded the matching package, run the following command, substituting
the downloaded filename:

```sh
sudo dnf install ./linkwise-modem-0.1.1-1.aarch64.rpm
linkwise pki capabilities
linkwise-modemd --version
linkwise-modemd --simulate
```

DNF installs the required system libraries. Use `sudo dnf upgrade ./FILE.rpm`
with the newer file to update. The simulation runs locally without a radio.

## Set up your station

Start with `man 1 linkwise` for client commands, audio and file transfer.
New builds add `man 1 linkwise-chat` for the terminal, `man 1 linkwise-pki`
for trust and QSL cards, and `man 1 linkwise-mail` for mail.
The 0.1.1 preview predates those three pages. Read the
[online command reference](https://8r4n.github.io/linkwise/docs/#manuals)
if a page is missing. Use `man 8 linkwise-modemd` for the daemon and
`man 5 linkwise-station` for the station configuration format.

Open `/usr/share/doc/linkwise-modem/Station-setup.md` for instructions on
selecting devices and creating `station.json`. Run audio checks as your
desktop user so Linkwise can access the current audio session.

## Run the modem service

Run only one station per device and port pair. To try a station before
enabling automatic startup, use `start` in place of `enable --now`.
Stop a foreground instance before starting the service.

### Desktop service for two-way audio or receive diagnostics

Save the file as `~/.config/linkwise/station.json`. For receive-only
diagnostics omit `bandwidth`. For two-way operation select the required
bandwidth and check the audio route first. A local client can cause
playback or arm automatic answering.

```sh
linkwise-modemd --check-config "$HOME/.config/linkwise/station.json"
linkwise-modemd --check-station "$HOME/.config/linkwise/station.json"
systemctl --user enable --now linkwise-modem.service
journalctl --user -u linkwise-modem.service -n 50
```

Run each command after the preceding check succeeds. After configuration
changes use `systemctl --user restart linkwise-modem.service`. To stop the
service and disable automatic startup, use
`systemctl --user disable --now linkwise-modem.service`.

### System service for receive diagnostics

The current system unit uses a private runtime directory at
`/run/linkwise-modem` for audio locks. Check the installed unit with
`systemctl cat linkwise-modem.service`. If an older unit still sets
`HOME=/nonexistent`, use the desktop service or a foreground process
with a writable home for two-way audio. The audio check skips the lock.
Use only one service or account per device.

For a dedicated receive-only station, put administrator-owned
`station.json` and any profile under `/etc/linkwise`. Omit `bandwidth`.
The system service needs read access to the files and direct ALSA access
to the capture device.

```sh
linkwise-modemd --check-config /etc/linkwise/station.json
sudo systemctl enable --now linkwise-modem.service
sudo journalctl -u linkwise-modem.service -n 50
```

With netcat installed, run `nc 127.0.0.1 8300` for one receive status
snapshot. Substitute the configured command port if it differs. A
`ready` value of `true` means capture has started. To stop the system
service and disable automatic startup, use
`sudo systemctl disable --now linkwise-modem.service`.

### SELinux

Keep SELinux enforcing. The RPM installs policy for the system service.
After creating or replacing configuration, restore its labels and verify
the running domain:

```sh
sudo restorecon -Rv /etc/linkwise
ls -Z /usr/bin/linkwise-modemd /etc/linkwise/station.json
ps -Z -p "$(systemctl show -p MainPID --value linkwise-modem)"
sudo ausearch -m AVC,USER_AVC -ts recent -i
```

Expect `linkwise_modem_exec_t` on the executable, `linkwise_modem_etc_t` on
configuration, and `linkwise_modem_t` on the system service. The policy
labels the default command and data ports, TCP 8300 and 8301, with
`linkwise_modem_port_t`. An administrator using different ports must
assign that port type and resolve any existing
port-label conflict. The desktop service runs in the caller's user domain.

Fedora enforcement testing and DISA STIG qualification are separate checks.
Qualify the intended STIG-covered OS image, policy variant, and site baseline
before deployment.

## Uninstall

Close running Linkwise commands, then run `sudo dnf remove linkwise-modem`.
Station files saved in your home directory remain available.
