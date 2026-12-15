# Prévia do modem Linkwise para Ubuntu

O Linkwise fornece um modem de software bidirecional, diagnóstico de estação e simulações locais. Consulte Station Setup para roteamento de áudio e ajustes de transmissão.

O instalador atual inclui [chat com criptografia opcional](../../../../../../docs/install/encrypted-chat.md) para testes privados apenas com software. A criptografia vem desativada por padrão. Antes de cadastrar identidades de teste descartáveis, verifique a versão instalada com `linkwise pki capabilities`. Pacotes antigos podem não incluir esse recurso experimental.

A [configuração guiada](../../../../../../docs/install/encrypted-chat.md#guided-setup) foi adicionada após a versão `v0.1.1-preview`. Se `linkwise pki setup --help` estiver disponível, execute `linkwise pki setup demo` com sua conta de usuário habitual para testar o chat criptografado e as confirmações de recebimento assinadas em memória. Use `linkwise pki setup` para gerar uma solicitação de certificado da estação.

## Instalar ou atualizar

Execute `dpkg --print-architecture` para identificar sua arquitetura. No diretório do download, execute os comandos substituindo o nome do arquivo pelo do pacote correspondente.

```sh
sudo apt install ./linkwise-modem_0.1.1_arm64.deb
linkwise pki capabilities
linkwise-modemd --version
linkwise-modemd --simulate
```

APT instala as bibliotecas necessárias. Para atualizar, use o mesmo comando com o arquivo novo. A simulação é local e sem rádio.

## Configurar a estação

Use `man 8 linkwise-modemd` para os comandos e `man 5 linkwise-station` para o formato. Consulte `/usr/share/doc/linkwise-modem/Station-setup.md` para selecionar dispositivos e criar `station.json`. Faça os testes como usuário da sessão de desktop para acessar o áudio.

## Executar o serviço do modem

Em uma estação de desktop, salve a configuração em `~/.config/linkwise/station.json` e execute os comandos abaixo.

```sh
linkwise-modemd --check-config "$HOME/.config/linkwise/station.json"
linkwise-modemd --check-station "$HOME/.config/linkwise/station.json"
systemctl --user enable --now linkwise-modem.service
journalctl --user -u linkwise-modem.service -n 50
```

Para uma estação dedicada, coloque a configuração e os perfis pertencentes ao administrador em `/etc/linkwise`. O serviço precisa ler os arquivos e acessar diretamente as entradas e saídas ALSA configuradas. Use apenas um serviço para os mesmos dispositivos e portas.

> Use o serviço do sistema apenas para diagnóstico de recepção e omita `bandwidth`. Para operação nos dois sentidos, use o serviço do usuário. Veja [#166](https://github.com/8r4n/linkwise/issues/166)

```sh
linkwise-modemd --check-config /etc/linkwise/station.json
sudo systemctl enable --now linkwise-modem.service
sudo journalctl -u linkwise-modem.service -n 50
```

Com `bandwidth` configurado, o modem abre as duas portas no loopback IPv4. Sem o campo, a porta de comando fornece diagnóstico de recepção em JSON. Consulte com `nc 127.0.0.1 8300`.

## Desinstalar

Feche os comandos Linkwise em execução e rode `sudo apt remove linkwise-modem`. Os arquivos da estação na pasta pessoal permanecem disponíveis.
