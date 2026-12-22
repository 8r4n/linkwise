# APC BE550G bench power cutoff

This is an operator-invoked, **whole-bank power-off request** for the
US [APC BE550G](https://www.se.com/us/en/product/BE550G/apc-backups-es-550va-120v-8-nema-outlets-4-surge/).
The software has no power-on, cycle, retry, radio or MCP command. It cannot
run through a frozen Jetson, failed USB bus or failed NUT service. Keep the
manual station power stop within reach. Do not wait for this tool in an
emergency.

## Test plan

Use the [APC bench test plan and fillable record](../../docs/testing/apc-test-plan.pdf)
for the staged evaluation in [issue 191](https://github.com/8r4n/linkwise/issues/191).
Start with the offline tests at the end of this guide and read-only inspection.
The first authorized switching trial uses an isolated lamp. Record the
physical outcome separately from the server response. Stop on uncertainty,
unexpected restart or an exceeded time limit. Leave the radio disconnected
until the lamp tests pass and the supply test has separate clearance.

## Wiring and limits

- Treat all four **Battery Backup + Surge** outlets as one switchable
  group. Leave the other three empty. Keep the Jetson, network, monitor
  and essential loads on separate power. Surge-only outlets are unsuitable
  for the supply. Never assume individual outlet control.
- Use the matching APC data cable from the UPS data port to Jetson USB.
  Avoid telephone/network surge ports. Verify the physical model label.
  A [related ES 550 report](https://networkupstools.org/ddl/APC/Back-UPS_ES_550.html)
  supports trying the USB HID driver. Firmware support on each unit still
  needs testing.
- Start with **only a small lamp** on the battery-backed group. Before
  connecting the supply, check the supply manufacturer's waveform and
  inrush limits, AC input at maximum planned load and both UPS limits
  (330 W and 550 VA per the [APC data sheet](https://media.distributordatasolutions.com/xml_apc/2024q1/documents/2643b1dec6d88b07c8b2515bcfae8ec36a04682e.pdf)).
  Radio RF watts cannot establish AC demand. Identify any alternate DC
  path that could keep the radio powered.
- A powered-down bank can come back unexpectedly. Treat it as energized
  for electrical work. No wiring inside the UPS or supply is required.

## Prepare a dedicated local NUT instance

Use Linux, Python 3.8+ and Network UPS Tools (NUT). Run the Python tool
unprivileged from the checkout root. The examples target Ubuntu 20.04
with NUT 2.7.4. Only configure a dedicated instance on a trusted machine.
The local NUT protocol carries the password in clear text on loopback.
Protect the host and service. Do not expose the port or put the password
in arguments, source control or logs.

1. Identify the UPS via `lsusb -d 051d:`. This version accepts exactly
   one APC device with ID `051d:0002` and a readable unique USB serial.
   Compare the USB serial with the label. Keep it private. Stop on
   mismatch, an unsupported model or another UPS manager such as apcupsd.

   ```sh
   for vendor in /sys/bus/usb/devices/*/idVendor; do
       if [ "$(cat "$vendor")" = 051d ]; then
           cat "${vendor%/*}/idProduct" "${vendor%/*}/serial"
       fi
   done
   ```

2. In a maintenance window, install `nut-server` and `nut-client` through
   the distribution. On a fresh dedicated Jetson installation use
   `sudo apt-get install nut-server nut-client`. Review any existing UPS
   configuration before starting services. Keep host shutdown automation
   (upsmon, automated FSD and killpower hooks) out of this bench setup.
   This UPS is dedicated to the load and does not power the Jetson.

3. In `/etc/nut/ups.conf`, use only this stanza. Replace
   `LABEL_SERIAL` with the exact USB serial. The [USB HID driver](https://networkupstools.org/docs/man/usbhid-ups.html)
   treats the serial as a regular expression. The tool accepts only
   letters, digits and hyphens for serials.

   ```ini
   [bench]
       driver = usbhid-ups
       port = auto
       vendorid = 051d
       productid = 0002
       serial = LABEL_SERIAL
   ```

4. Make `LISTEN 127.0.0.1 3493` the sole listener in
   `/etc/nut/upsd.conf`. In `/etc/nut/upsd.users`, create one
   [command-specific account](https://networkupstools.org/docs/man/upsd.users.html).
   Replace the placeholder with a unique random secret, for example 32
   random bytes encoded as 64 hex characters. Keep the file readable
   only by root and the NUT service account. Grant no other commands,
   `SET` or `FSD`.

   ```ini
   [bench_cut]
       password = REPLACE_SECRET
       instcmds = load.off
   ```

5. On the Ubuntu 20.04 systemd packages, starting `nut-server.service`
   also requests `nut-driver.service`. Start these only after reviewing
   the dedicated configuration. Leave `nut-monitor` unused. Verify the
   listener, driver and read-only capability report.

   ```sh
   sudo systemctl start nut-server.service
   systemctl is-active nut-driver.service nut-server.service
   ss -ltn 'sport = :3493'
   upsc bench@127.0.0.1 ups.model
   upscmd -l bench@127.0.0.1
   python3 tools/bench-power/apc_cutoff.py inspect
   ```

   Expect `inspect_only` and an exact `load.off` capability. A related
   model name or a listing for `load.off.delay` alone is insufficient.
   Inspection uses only LIST and GET and needs no credentials.

## Request one power cut

With the bank isolated, create a private file outside the checkout,
for example `~/.config/linkwise/bench.json`, owned by the calling user
with mode 0600. Use the same serial and secret as above. Set
`dedicated_bank` to true only after checking every outlet.

```json
{
  "serial": "LABEL_SERIAL",
  "password": "REPLACE_SECRET",
  "dedicated_bank": true
}
```

**The next command can remove AC power from the entire backup bank.**
Run it only for an explicitly authorized cut. For first commissioning
use the isolated lamp with the radio supply disconnected.

```sh
python3 tools/bench-power/apc_cutoff.py cut \
  --profile "$HOME/.config/linkwise/bench.json" --confirm-whole-bank-off
```

The client checks the USB serial, sole NUT alias, driver, vendor,
product, serial, model, status and advertised commands. It rechecks
both serials after sending credentials and requests exactly one
[`load.off`](https://networkupstools.org/docs/user-manual.chunked/apcs03.html).
The socket budget is one second to connect and three seconds for the
protocol. These are software timeouts. Actual switch delay is unknown.

| Exit | JSON outcome | Operator action |
| --- | --- | --- |
| 0 | `inspect_only` | Capability check only. No switching requested. |
| 0 | `off_request_accepted` | NUT acknowledged the request. Verify the actual load immediately. |
| 2 | `no_command_sent` | Preflight failed. Check USB, profile, service and capabilities. Invalid CLI syntax also exits 2 with usage. |
| 3 | `outcome_unknown` | The request may have reached the UPS. Check locally and avoid blind retries. |

Every JSON result includes `power_verified: false`. If output is lost,
the program is interrupted or the load remains energized, assume power
is present and use the manual stop. Leave transmission inhibited.

## Commissioning and limitations

With separate authorization, time lamp extinction under utility and
battery operation and check for automatic restart after AC restoration,
USB reconnection and host restart. Follow the manufacturer's procedures.
Reject unexpected restart or unreliable switching. After validating the
supply ratings, repeat with transmission physically inhibited and measure
DC decay and radio power loss. Remove the supply from the bank before
restoring power for maintenance. Keep RF release evidence separate.
[Issue 191](https://github.com/8r4n/linkwise/issues/191) tracks qualification
and any later supervisor integration.

Run `python3 -m unittest discover -s tools/bench-power -v` for offline
tests with simulated sysfs and sockets. They require no UPS or NUT
installation and cannot demonstrate a physical cutoff.
