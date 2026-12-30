# Linkwise-Modemvorschau für macOS

Linkwise bietet ein bidirektionales Softwaremodem, Stationsdiagnosen und lokale Simulationen. Siehe Station Setup für Audioführung und Sendeeinstellungen.

Das aktuelle Installationspaket enthält einen [optional verschlüsselten Chat](../../../../../../docs/install/encrypted-chat.md) für private Tests ohne Funkhardware. Die Verschlüsselung ist standardmäßig deaktiviert. Prüfen Sie die installierte Version mit `linkwise pki capabilities`, bevor Sie einmalige Testidentitäten registrieren. Ältere Pakete enthalten diese experimentelle Funktion möglicherweise nicht.

Die [geführte Einrichtung](../../../../../../docs/install/encrypted-chat.md#guided-setup) wurde nach `v0.1.1-preview` hinzugefügt. Wenn `linkwise pki setup --help` verfügbar ist, testen Sie mit `linkwise pki setup demo` als normaler Benutzer verschlüsselte Nachrichten und signierte Empfangsbestätigungen im Arbeitsspeicher. Mit `linkwise pki setup` erstellen Sie eine Zertifikatsanfrage für Ihre Station.

## Installieren oder aktualisieren

1. Prüfen Sie in Apple-Menü → Über diesen Mac den Chip oder Prozessor. Wählen Sie `macos-arm64.pkg` für Apple-Chips oder `macos-x86_64.pkg` für Intel.
2. Öffnen Sie das Paket im Installationsprogramm. Folgen Sie den Anweisungen mit einem Administratorkonto. Aktualisieren Sie auf dieselbe Weise mit dem neueren Paket. Bewahren Sie die Stationskonfiguration im Benutzerordner auf.
3. Öffnen Sie Terminal und führen Sie die folgenden Befehle aus.

   ```sh
   /usr/local/bin/linkwise pki capabilities
   /usr/local/bin/linkwise-modemd --version
   /usr/local/bin/linkwise-modemd --simulate
   ```

Aktualisieren Sie `/usr/local/bin/linkwise` zusammen mit der zugehörigen Bibliothek in `/usr/local/lib/linkwise`. Wenn Sie nur das Programm verschieben, findet es die Bibliothek möglicherweise nicht mehr über den relativen Pfad.

Die Simulation läuft lokal ohne Funkgerät. Entwicklungspakete können unsigniert sein. Wenn macOS das Paket ablehnt, fragen Sie den Anbieter nach einem signierten und notarisierten Build.

## Station einrichten

Öffnen Sie die Befehlsreferenz mit `man 8 linkwise-modemd` und das Konfigurationsformat mit `man 5 linkwise-station`. Die Datei `/usr/local/share/doc/linkwise-modem/Station-setup.md` erklärt die Geräteauswahl und `station.json`. Bei verweigerter Aufnahme prüfen Sie Systemeinstellungen → Datenschutz & Sicherheit → Mikrofon für Terminal.

## Modem-Anmeldeagent ausführen

Unter macOS 13 oder neuer speichern Sie die Konfiguration in `~/Library/Application Support/Linkwise/station.json`. Führen Sie anschließend den folgenden Befehl aus.

```sh
"/Applications/Linkwise Station.app/Contents/MacOS/LinkwiseStation" enable
```

Erlauben Sie bei Bedarf den Mikrofonzugriff und das Hintergrundobjekt in den Systemeinstellungen. Verwenden Sie denselben Befehl mit `status` für den Registrierungsstatus oder mit `disable`, um die Registrierung vor der Deinstallation aufzuheben.

## Deinstallieren

Beenden Sie laufende Linkwise-Befehle. Entfernen Sie die installierten Dateien und den Paketbeleg.

```sh
sudo rm -f /usr/local/bin/linkwise /usr/local/bin/linkwise-modemd \
  /usr/local/share/doc/linkwise-modem/Install.md \
  /usr/local/share/doc/linkwise-modem/LICENSE \
  /usr/local/share/doc/linkwise-modem/THIRD-PARTY-NOTICES.txt \
  /usr/local/share/doc/linkwise-modem/Station-setup.md \
  /usr/local/share/doc/linkwise-modem/encrypted-chat.md \
  /usr/local/share/doc/linkwise-modem/pki-issuer.md \
  /usr/local/share/doc/linkwise-modem/experimental-pq-chat.md \
  /usr/local/share/doc/linkwise-modem/pq-enrollment.md \
  /usr/local/share/doc/linkwise-modem/pq-proof-history.md \
  /usr/local/share/doc/linkwise-modem/chat.md \
  /usr/local/share/doc/linkwise-modem/pki.md \
  /usr/local/share/doc/linkwise-modem/secure-transfer.md \
  /usr/local/share/man/man1/linkwise.1 \
  /usr/local/share/man/man1/linkwise-chat.1 \
  /usr/local/share/man/man1/linkwise-mail.1 \
  /usr/local/share/man/man1/linkwise-pki.1 \
  /usr/local/share/man/man8/linkwise-modemd.8 \
  /usr/local/share/man/man5/linkwise-station.5
sudo rm -rf "/Applications/Linkwise Station.app"
if [ -d /usr/local/lib/linkwise ] && [ ! -L /usr/local/lib/linkwise ]; then
  sudo rm -f /usr/local/lib/linkwise/libaws_lc_fips_*_crypto.dylib
  sudo rmdir /usr/local/lib/linkwise
fi
sudo pkgutil --forget io.github.8r4n.linkwise.modem
```

Stationsdateien im Benutzerordner bleiben erhalten.
