# Linkwise on Fedora

This local Fedora Rawhide build contains the `linkwise` command and the `linkwise-modemd` station daemon. Run `linkwise pki capabilities` to see which optional features this build supports. To test a local build on a Fedora system using targeted SELinux, place the main RPM for your architecture and its matching `noarch` policy RPM in one directory. Run these commands from that directory.

```sh
sudo dnf5 install ./linkwise-modem-[0-9]*."$(uname -m)".rpm ./linkwise-modem-selinux-*.noarch.rpm
linkwise --version
linkwise-modemd --version
linkwise-modemd --simulate
```

The simulation runs without radio hardware. The main RPM requires the matching policy package when `selinux-policy-targeted` is installed. On a system without that policy, install the main RPM alone.

## Start a station

The system and per-user services are optional and disabled under Fedora's default presets. Choose one. For a system station, create `/etc/linkwise/station.json` using the example in `/usr/share/doc/linkwise-modem/Station-setup.md`. List the available devices, select the input and output in the configuration, then check it before starting the service.

```sh
linkwise-modemd --audio-devices
linkwise-modemd --check-config /etc/linkwise/station.json
linkwise-modemd --check-station /etc/linkwise/station.json
if selinuxenabled; then sudo restorecon -Rv /etc/linkwise; fi
sudo systemctl enable --now linkwise-modem.service
systemctl status linkwise-modem.service
```

For a desktop station, use `~/.config/linkwise/station.json`, run the same checks against that file, and start it with `systemctl --user enable --now linkwise-modem.service`. See `man 5 linkwise-station` for the configuration fields and `man 8 linkwise-modemd` for daemon options.

## Existing installations and removal

This 0.1.1 preview sorts after 0.1.0 and before the final 0.1.1. Check the proposed transaction before accepting it. Back up your station configuration before choosing an explicit migration. The Rocky mail and full packages also supply services outside the Fedora modem package.

Remove the modem with `sudo dnf5 remove linkwise-modem`. DNF also removes its dependent policy package if installed. The operator-created station configuration stays on disk.
