# Ubuntu 版 Linkwise 调制解调器预览

Linkwise 提供双向软件调制解调器、台站诊断和本地模拟。音频布线及发射设置请参阅 Station Setup。

当前安装包提供[可选的加密聊天功能](../../../../../../docs/install/encrypted-chat.md)，仅供在隔离环境中进行纯软件测试。聊天默认不加密。注册一次性测试身份之前，请运行 `linkwise pki capabilities` 检查已安装的版本。旧版安装包可能不含此实验性功能。

[引导式设置](../../../../../../docs/install/encrypted-chat.md#guided-setup)在 `v0.1.1-preview` 之后加入。如果 `linkwise pki setup --help` 可用，请以普通用户身份运行 `linkwise pki setup demo`，在内存中测试加密聊天和带签名的回执。运行 `linkwise pki setup` 可为台站创建证书签名请求。

## 安装或更新

运行 `dpkg --print-architecture` 确认架构。在下载目录执行以下命令，将示例文件名替换为对应软件包的实际文件名。

```sh
sudo apt install ./linkwise-modem_0.1.1_arm64.deb
linkwise pki capabilities
linkwise-modemd --version
linkwise-modemd --simulate
```

APT 会安装所需系统库。更新时使用同一安装命令，但指定新版文件。模拟在本机运行，无需无线电台。

## 配置台站

使用 `man 8 linkwise-modemd` 查看命令，使用 `man 5 linkwise-station` 查看格式。参阅 `/usr/share/doc/linkwise-modem/Station-setup.md` 选择设备并创建 `station.json`。以桌面用户身份检查音频，以便访问当前音频会话。

## 运行调制解调器服务

桌面台站将配置保存到 `~/.config/linkwise/station.json`，然后运行以下命令。

```sh
linkwise-modemd --check-config "$HOME/.config/linkwise/station.json"
linkwise-modemd --check-station "$HOME/.config/linkwise/station.json"
systemctl --user enable --now linkwise-modem.service
journalctl --user -u linkwise-modem.service -n 50
```

专用台站在 `/etc/linkwise` 下保存由管理员拥有的配置和配置文件。服务必须能够读取文件，并通过 ALSA 直接访问指定的输入和输出设备。每组设备和端口只能由一个服务使用。

> 系统服务仅用于接收诊断，请省略 `bandwidth`。双向通信请使用用户服务。详见 [#166](https://github.com/8r4n/linkwise/issues/166)

```sh
linkwise-modemd --check-config /etc/linkwise/station.json
sudo systemctl enable --now linkwise-modem.service
sudo journalctl -u linkwise-modem.service -n 50
```

设置 `bandwidth` 后，调制解调器在 IPv4 回环地址打开控制和数据端口。未设置时，控制端口以 JSON 提供接收诊断。使用 `nc 127.0.0.1 8300` 读取。

## 卸载

关闭运行中的 Linkwise 命令，再运行 `sudo apt remove linkwise-modem`。主目录中的台站文件会保留。
