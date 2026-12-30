# Versión preliminar del módem Linkwise para macOS

Linkwise ofrece un módem bidireccional, diagnósticos de estación y simulaciones locales. Consulta Station Setup para el audio y los ajustes de transmisión.

El instalador actual incluye [chat con cifrado opcional](../../../../../../docs/install/encrypted-chat.md) para pruebas privadas solo con software. El cifrado está desactivado de forma predeterminada. Antes de registrar identidades de prueba desechables, comprueba la versión instalada con `linkwise pki capabilities`. Los paquetes antiguos pueden carecer de esta función experimental.

La [configuración guiada](../../../../../../docs/install/encrypted-chat.md#guided-setup) se incorporó después de `v0.1.1-preview`. Si funciona `linkwise pki setup --help`, ejecuta `linkwise pki setup demo` con tu cuenta habitual para probar el chat cifrado y los acuses de recibo firmados en memoria. Usa `linkwise pki setup` para crear la solicitud de certificado de tu estación.

## Instalar o actualizar

1. En Menú Apple → Acerca de este Mac, comprueba el chip o procesador. Elige `macos-arm64.pkg` para Apple silicon o `macos-x86_64.pkg` para Intel.
2. Abre el paquete en el Instalador y sigue los pasos. Necesitas una cuenta de administrador. Instala paquetes posteriores del mismo modo. Guarda la configuración de estación en tu carpeta personal.
3. Abre Terminal y ejecuta los comandos siguientes.

   ```sh
   /usr/local/bin/linkwise pki capabilities
   /usr/local/bin/linkwise-modemd --version
   /usr/local/bin/linkwise-modemd --simulate
   ```

Actualiza `/usr/local/bin/linkwise` junto con la biblioteca correspondiente de `/usr/local/lib/linkwise`. Si solo mueves el ejecutable, es posible que no encuentre la biblioteca mediante la ruta relativa.

La simulación se ejecuta localmente y sin radio. Los paquetes de desarrollo pueden carecer de firma. Si macOS lo rechaza, pide al distribuidor una compilación firmada y notarizada.

## Configurar la estación

Ejecuta `man 8 linkwise-modemd` para los comandos y `man 5 linkwise-station` para el formato. Abre `/usr/local/share/doc/linkwise-modem/Station-setup.md` para elegir dispositivos y crear `station.json`. Si se deniega la captura, revisa Ajustes del Sistema → Privacidad y seguridad → Micrófono para Terminal.

## Ejecutar el agente de inicio de sesión del módem

En macOS 13 o posterior, guarda la configuración en `~/Library/Application Support/Linkwise/station.json` y ejecuta este comando.

```sh
"/Applications/Linkwise Station.app/Contents/MacOS/LinkwiseStation" enable
```

Si se solicita, da acceso al micrófono y permite el elemento en segundo plano en Ajustes del Sistema. Usa el mismo comando con `status` para consultar el registro o con `disable` para quitarlo antes de desinstalar.

## Desinstalar

Cierra los comandos de Linkwise activos y retira los archivos instalados y el recibo del paquete.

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

Los archivos de estación guardados en tu carpeta personal se conservan.
