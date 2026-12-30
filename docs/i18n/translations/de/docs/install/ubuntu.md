# Linkwise-Modemvorschau für Ubuntu

Linkwise bietet ein bidirektionales Softwaremodem, Stationsdiagnosen und lokale Simulationen. Siehe Station Setup für Audioführung und Sendeeinstellungen.

Das aktuelle Installationspaket enthält einen [optional verschlüsselten Chat](../../../../../../docs/install/encrypted-chat.md) für private Tests ohne Funkhardware. Die Verschlüsselung ist standardmäßig deaktiviert. Prüfen Sie die installierte Version mit `linkwise pki capabilities`, bevor Sie einmalige Testidentitäten registrieren. Ältere Pakete enthalten diese experimentelle Funktion möglicherweise nicht.

Die [geführte Einrichtung](../../../../../../docs/install/encrypted-chat.md#guided-setup) wurde nach `v0.1.1-preview` hinzugefügt. Wenn `linkwise pki setup --help` verfügbar ist, testen Sie mit `linkwise pki setup demo` als normaler Benutzer verschlüsselte Nachrichten und signierte Empfangsbestätigungen im Arbeitsspeicher. Mit `linkwise pki setup` erstellen Sie eine Zertifikatsanfrage für Ihre Station.

## Installieren oder aktualisieren

Ermitteln Sie mit `dpkg --print-architecture` Ihre Architektur. Führen Sie die Befehle im Downloadverzeichnis aus und setzen Sie den Namen des passenden Pakets ein.

```sh
sudo apt install ./linkwise-modem_0.1.1_arm64.deb
linkwise pki capabilities
linkwise-modemd --version
linkwise-modemd --simulate
```

APT installiert die benötigten Bibliotheken. Aktualisieren Sie mit demselben Installationsbefehl und der neueren Datei. Die Simulation läuft lokal ohne Funkgerät.

## Station einrichten

Verwenden Sie `man 8 linkwise-modemd` für Befehle und `man 5 linkwise-station` für das Format. `/usr/share/doc/linkwise-modem/Station-setup.md` erklärt Geräteauswahl und `station.json`. Führen Sie Audiotests als Desktopbenutzer aus, damit die Audiositzung erreichbar ist.

## Modemdienst ausführen

Speichern Sie für eine Desktopstation die Konfiguration in `~/.config/linkwise/station.json` und führen Sie die folgenden Befehle aus.

```sh
linkwise-modemd --check-config "$HOME/.config/linkwise/station.json"
linkwise-modemd --check-station "$HOME/.config/linkwise/station.json"
systemctl --user enable --now linkwise-modem.service
journalctl --user -u linkwise-modem.service -n 50
```

Bei einer eigenen Station legen Sie Konfiguration und Profile im Besitz des Administrators unter `/etc/linkwise` ab. Der Dienst braucht Lesezugriff und direkten ALSA-Zugriff auf die konfigurierten Geräte. Verwenden Sie nur einen Dienst pro Geräte- und Portkombination.

> Den Systemdienst nur zur Empfangsdiagnose verwenden und `bandwidth` weglassen. Für den bidirektionalen Betrieb den Benutzerdienst verwenden. Siehe [#166](https://github.com/8r4n/linkwise/issues/166)

```sh
linkwise-modemd --check-config /etc/linkwise/station.json
sudo systemctl enable --now linkwise-modem.service
sudo journalctl -u linkwise-modem.service -n 50
```

Mit `bandwidth` öffnet das Modem beide Ports auf der IPv4-Loopback-Adresse. Ohne das Feld liefert der Befehlsport Empfangsdiagnosen als JSON. Rufen Sie sie mit `nc 127.0.0.1 8300` ab.

## Deinstallieren

Beenden Sie laufende Linkwise-Befehle und führen Sie `sudo apt remove linkwise-modem` aus. Stationsdateien im Benutzerordner bleiben erhalten.
