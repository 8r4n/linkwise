# Pratinjau modem Linkwise untuk Fedora

Linkwise menyediakan modem perangkat lunak dua arah, diagnostik stasiun, dan simulasi lokal. Lihat Station Setup untuk jalur audio dan pengaturan transmisi.

Penginstal saat ini menyertakan [obrolan dengan enkripsi opsional](../../../../../../docs/install/encrypted-chat.md) untuk pengujian privat yang hanya menggunakan perangkat lunak. Secara bawaan, enkripsi tidak aktif. Periksa versi yang terpasang dengan `linkwise pki capabilities` sebelum mendaftarkan identitas uji sekali pakai. Paket lama mungkin belum menyertakan fitur eksperimental ini.

[Penyiapan terpandu](../../../../../../docs/install/encrypted-chat.md#guided-setup) ditambahkan setelah `v0.1.1-preview`. Jika `linkwise pki setup --help` tersedia, jalankan `linkwise pki setup demo` dengan akun biasa untuk menguji percakapan terenkripsi dan tanda terima bertanda tangan di memori. Gunakan `linkwise pki setup` untuk membuat permintaan sertifikat stasiun.

## Instal atau perbarui

Jalankan `uname -m` untuk mengetahui arsitektur. Jalankan perintah berikut di direktori unduhan dan ganti nama berkas dengan nama paket yang sesuai.

```sh
sudo dnf install ./linkwise-modem-0.1.1-1.aarch64.rpm
linkwise pki capabilities
linkwise-modemd --version
linkwise-modemd --simulate
```

DNF memasang pustaka sistem yang diperlukan. Perbarui dengan `sudo dnf upgrade ./FILE.rpm` dan berkas baru. Simulasi berjalan lokal tanpa radio.

## Atur stasiun

Gunakan `man 8 linkwise-modemd` untuk perintah dan `man 5 linkwise-station` untuk format. Lihat `/usr/share/doc/linkwise-modem/Station-setup.md` untuk memilih perangkat dan membuat `station.json`. Jalankan pemeriksaan sebagai pengguna desktop agar Linkwise dapat mengakses sesi audio.

## Jalankan layanan modem

Untuk stasiun desktop, simpan konfigurasi di `~/.config/linkwise/station.json`, lalu jalankan perintah berikut.

```sh
linkwise-modemd --check-config "$HOME/.config/linkwise/station.json"
linkwise-modemd --check-station "$HOME/.config/linkwise/station.json"
systemctl --user enable --now linkwise-modem.service
journalctl --user -u linkwise-modem.service -n 50
```

Untuk stasiun khusus, simpan konfigurasi dan profil milik administrator di `/etc/linkwise`. Layanan harus dapat membaca berkas dan mengakses langsung masukan serta keluaran ALSA yang diatur. Gunakan satu layanan saja untuk perangkat dan pasangan porta yang sama.

> Gunakan layanan sistem hanya untuk diagnostik penerimaan dan hilangkan `bandwidth`. Untuk komunikasi dua arah, gunakan layanan pengguna. Lihat [#166](https://github.com/8r4n/linkwise/issues/166)

```sh
linkwise-modemd --check-config /etc/linkwise/station.json
sudo systemctl enable --now linkwise-modem.service
sudo journalctl -u linkwise-modem.service -n 50
```

Jika `bandwidth` diatur, kedua porta modem terbuka pada loopback IPv4. Jika kolom ini dihilangkan, porta perintah menampilkan diagnostik penerimaan JSON. Baca dengan `nc 127.0.0.1 8300`.

### SELinux

Pertahankan SELinux dalam mode enforcing. RPM memasang kebijakan layanan sistem. Setelah membuat atau mengganti konfigurasi, pulihkan label dan verifikasi domain yang aktif.

```sh
sudo restorecon -Rv /etc/linkwise
ls -Z /usr/bin/linkwise-modemd /etc/linkwise/station.json
ps -Z -p "$(systemctl show -p MainPID --value linkwise-modem)"
sudo ausearch -m AVC,USER_AVC -ts recent -i
```

Harapkan `linkwise_modem_exec_t` pada program, `linkwise_modem_etc_t` pada konfigurasi, dan `linkwise_modem_t` pada layanan sistem. Porta TCP 8300 dan 8301 bertipe `linkwise_modem_port_t`. Untuk porta lain, tetapkan tipe tersebut dan selesaikan konflik label. Layanan desktop berjalan di domain pengguna yang menjalankannya.

Uji penegakan SELinux Fedora dan kualifikasi DISA STIG merupakan pemeriksaan terpisah. Kualifikasikan citra OS yang tercakup STIG, varian kebijakan, dan konfigurasi dasar lokasi sebelum penerapan.

## Hapus instalasi

Hentikan perintah Linkwise yang berjalan lalu jalankan `sudo dnf remove linkwise-modem`. Berkas stasiun di direktori pribadi tetap tersedia.
