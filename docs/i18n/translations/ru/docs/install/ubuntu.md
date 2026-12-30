# Предварительная версия модема Linkwise для Ubuntu

Linkwise предоставляет двусторонний программный модем, диагностику станции и локальную симуляцию. Маршрутизация звука и настройки передачи описаны в Station Setup.

Текущий установщик включает [чат с необязательным шифрованием](../../../../../../docs/install/encrypted-chat.md) для закрытых тестов без радиооборудования. По умолчанию шифрование выключено. Прежде чем регистрировать одноразовые тестовые удостоверения, проверьте установленную версию командой `linkwise pki capabilities`. В старых пакетах эта экспериментальная функция может отсутствовать.

[Пошаговая настройка](../../../../../../docs/install/encrypted-chat.md#guided-setup) появилась после версии `v0.1.1-preview`. Если доступна команда `linkwise pki setup --help`, запустите `linkwise pki setup demo` от обычного пользователя, чтобы проверить в памяти шифрование чата и подписи подтверждений получения. Для создания запроса на сертификат станции запустите `linkwise pki setup`.

## Установка или обновление

Узнайте архитектуру командой `dpkg --print-architecture`. В каталоге загрузки выполните следующие команды, подставив имя подходящего пакета.

```sh
sudo apt install ./linkwise-modem_0.1.1_arm64.deb
linkwise pki capabilities
linkwise-modemd --version
linkwise-modemd --simulate
```

APT устанавливает нужные системные библиотеки. Для обновления выполните ту же команду с новым файлом. Симуляция работает локально без радио.

## Настройка станции

Откройте `man 8 linkwise-modemd` для команд и `man 5 linkwise-station` для формата. Выбор устройств и создание `station.json` описаны в `/usr/share/doc/linkwise-modem/Station-setup.md`. Проверяйте звук от пользователя рабочего стола, чтобы был доступен текущий аудиосеанс.

## Запуск службы модема

Для настольной станции сохраните настройки в `~/.config/linkwise/station.json` и выполните следующие команды.

```sh
linkwise-modemd --check-config "$HOME/.config/linkwise/station.json"
linkwise-modemd --check-station "$HOME/.config/linkwise/station.json"
systemctl --user enable --now linkwise-modem.service
journalctl --user -u linkwise-modem.service -n 50
```

Для выделенной станции храните файлы настроек и профиля с владельцем-администратором в `/etc/linkwise`. Службе нужен доступ к чтению файлов и прямой доступ ALSA к указанным входу и выходу. Для одного набора устройств и портов используйте одну службу.

> Используйте системную службу только для диагностики приёма и не задавайте `bandwidth`. Для двусторонней связи используйте пользовательскую службу. См. [#166](https://github.com/8r4n/linkwise/issues/166)

```sh
linkwise-modemd --check-config /etc/linkwise/station.json
sudo systemctl enable --now linkwise-modem.service
sudo journalctl -u linkwise-modem.service -n 50
```

С полем `bandwidth` модем открывает порты команд и данных на loopback IPv4. Без поля командный порт выдаёт диагностику приёма в JSON. Читайте её через `nc 127.0.0.1 8300`.

## Удаление

Завершите работающие команды Linkwise и выполните `sudo apt remove linkwise-modem`. Файлы станции в домашнем каталоге сохранятся.
