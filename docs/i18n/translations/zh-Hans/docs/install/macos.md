# macOS 版 Linkwise 调制解调器预览

Linkwise 提供双向软件调制解调器、台站诊断和本地模拟。音频布线及发射设置请参阅 Station Setup。

当前安装包提供[可选的加密聊天功能](../../../../../../docs/install/encrypted-chat.md)，仅供在隔离环境中进行纯软件测试。聊天默认不加密。注册一次性测试身份之前，请运行 `linkwise pki capabilities` 检查已安装的版本。旧版安装包可能不含此实验性功能。

[引导式设置](../../../../../../docs/install/encrypted-chat.md#guided-setup)在 `v0.1.1-preview` 之后加入。如果 `linkwise pki setup --help` 可用，请以普通用户身份运行 `linkwise pki setup demo`，在内存中测试加密聊天和带签名的回执。运行 `linkwise pki setup` 可为台站创建证书签名请求。

## 安装或更新

1. 在 Apple 菜单 → 关于本机中确认芯片或处理器。Apple 芯片使用 `macos-arm64.pkg`，Intel 使用 `macos-x86_64.pkg`。
2. 通过“安装器”打开软件包并依提示操作，需要管理员账户。更新时以同样方式运行新版软件包。将台站配置保存在个人主目录。
3. 打开“终端”并运行以下命令。

   ```sh
   /usr/local/bin/linkwise pki capabilities
   /usr/local/bin/linkwise-modemd --version
   /usr/local/bin/linkwise-modemd --simulate
   ```

请同时更新 `/usr/local/bin/linkwise` 和 `/usr/local/lib/linkwise` 中与之配套的库。若只移动命令行程序，它可能无法通过相对路径找到库。

模拟在本机运行，无需无线电台。开发软件包可能未签名。如果 macOS 拒绝该软件包，请向分发方索要已签名且通过公证的版本。

## 配置台站

使用 `man 8 linkwise-modemd` 查看命令参考，使用 `man 5 linkwise-station` 查看台站配置格式。打开 `/usr/local/share/doc/linkwise-modem/Station-setup.md`，按说明选择设备并创建 `station.json`。若录音被拒绝，请检查“系统设置 → 隐私与安全性 → 麦克风”中“终端”的权限。

## 运行调制解调器登录代理

在 macOS 13 或更高版本中，将台站配置保存到 `~/Library/Application Support/Linkwise/station.json`，然后运行以下命令。

```sh
"/Applications/Linkwise Station.app/Contents/MacOS/LinkwiseStation" enable
```

如果系统提示，请授予麦克风权限并在“系统设置”中批准后台项目。将同一命令的参数改为 `status` 可查看注册状态，卸载前可使用 `disable` 取消注册。

## 卸载

退出所有正在运行的 Linkwise 命令，然后删除已安装文件和软件包收据。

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

个人主目录中的台站文件会保留。
