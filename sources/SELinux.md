# Linkwise station policy on Fedora

The linkwise-modem-selinux package supplies two modules for Fedora's targeted
policy. Install it with the matching version and release of linkwise-modem.
The RPM scriptlets install the modules and request relabeling. Installing the
policy leaves station configuration and service activation to the operator.

## What the modules cover

* The linkwise_modem module defines the linkwise_modem_t domain for the system
  service. It labels /usr/bin/linkwise-modemd as linkwise_modem_exec_t and
  /etc/linkwise and its contents as linkwise_modem_etc_t. The service can read
  its configuration, access sound devices and notify the service manager.
* The linkwise_modem_ports module assigns linkwise_modem_port_t to TCP ports
  8300 and 8301. These labels apply system-wide. SELinux controls which ports
  the domain may bind. The application's listen address controls which network
  interfaces accept connections. Keep local-only listeners on 127.0.0.1.
* The per-user service reads a separate configuration in the user's home
  directory. The system policy does not assign the system configuration label
  to home directories.

## Check an installation

On a host with targeted SELinux, run these read-only checks. The semanage
command is provided by policycoreutils-python-utils. Check the configuration
file only after creating it as described in the main package's Install.md.

```sh
getenforce
sudo semodule -l | grep '^linkwise_modem'
sudo semanage port -l | grep -w linkwise_modem_port_t
ls -Zd /usr/bin/linkwise-modemd /etc/linkwise
matchpathcon -V /usr/bin/linkwise-modemd /etc/linkwise /etc/linkwise/station.json
```

If file labels differ from the policy defaults, first preview the changes with
`sudo restorecon -nRv /etc/linkwise /usr/bin/linkwise-modemd`. Check for
intentional local overrides before applying corrections. Resolve conflicting
port assignments with the local administrator. Custom ports need a separate
policy review.

## Investigate a denial

Check `systemctl status linkwise-modem.service` and, on a running station,
`ps -eZ | grep linkwise_modem_t`. Inspect recent denials with
`sudo ausearch -m AVC,USER_AVC -ts recent` when audit tools are installed.
Record the package versions, relevant labels and denied operation. Redact
station identifiers and private data before sharing a report. Keep enforcement
enabled. Do not generate broad allow rules from the audit log.

See linkwise-station(5), linkwise-modemd(8) and
/usr/share/doc/linkwise-modem/Install.md for configuration and removal.

## System service and retained configuration

The system service uses /run/linkwise-modem as a private runtime home.
Systemd creates the directory with mode 0700. The daemon keeps its
audio lease locks under .linkwise/audio-leases in this directory. The
policy labels the directory and locks linkwise_modem_run_t. No lease
state is needed after the service stops. Avoid running a second station
against the same devices.

On final removal, the policy scriptlet asks restorecon to apply the active
file-context defaults to retained paths under /etc/linkwise that still
have the old configuration type or have become unlabeled. It leaves
other valid types alone. Keep any site-specific mappings independent of
types defined by this package. If SELinux was disabled during removal,
check the retained configuration labels after re-enabling it. Use
`restorecon -nRv /etc/linkwise` to preview changes before making repairs.
