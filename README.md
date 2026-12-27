# OtterFTP

Bilgisayarın ile sunucu arasında dosya taşıyan masaüstü programı. [Cyberduck](https://cyberduck.io) örnek
alınarak Python ile yazıldı.

![OtterFTP](docs/ekran.png)

## Neler yapıyor?

- **Bağlantı:** SFTP, FTP, FTPS, WebDAV ve Dropbox
- **Dosya işlemleri:** gönderme, indirme, yeni klasör, ad değiştirme, silme, izinleri (chmod) değiştirme
- **Aktarım:** sıra, durdurma ve kaldığı yerden devam etme
- **Eşitleme:** iki klasörü karşılaştırıp eksik ya da eski olanları aktarma
- **Düzenleme:** sunucudaki dosyayı kendi editöründe açma, kaydedince geri gönderme
- **Kayıtlı bağlantılar:** şifreler sistemin anahtarlığında saklanır
- **Kese:** farklı klasörlerden dosya biriktirip tek seferde taşıma
- **Bildirim:** başka bir pencerede çalışırken aktarımlar bitince haber verir
- Menü çubuğu, klavye kısayolları (listesi F1'de), açık ve koyu tema

## Neden PySide6?

Ödev bir masaüstü ya da web uygulaması istiyordu. Dosya aktarım programı bilgisayardaki dosyalara doğrudan
erişmeli ve uzun süre arka planda çalışabilmeli, bu yüzden masaüstünü seçtik. PySide6, Qt'nin resmi Python
kütüphanesidir ve aynı kod Windows, macOS ve Linux'ta çalışır. Kullandığımız özellikleri:

| Qt özelliği | Programda nerede |
|---|---|
| Signal / Slot | Arka plandaki işin sonucunu arayüze güvenle iletmek |
| `QAction` | Düğme, menü, sağ tık menüsü ve kısayolun aynı komutu paylaşması |
| `QFileSystemModel` | Bilgisayardaki dosyaların listesi, değişince kendiliğinden yenilenir |
| Sürükle-bırak (`QMimeData`, `QDrag`) | İki liste ve keseler arasında dosya taşımak |
| `QSystemTrayIcon` | Aktarım bitince sistem bildirimi |
| QSS ve `QPalette` | Açık ve koyu tema |
| `QSettings` | Tema, pencere boyutu ve son klasörü hatırlamak |
| `QSplitter`, `QStackedWidget` | Boyutu ayarlanan bölmeler, karşılama ekranı |
| `QPainter`, `QSvgRenderer` | İlerleme çubuğu ve temaya uyan simgeler |
| `QTranslator` | Qt'nin hazır pencerelerinin Türkçe görünmesi |

## İndir

Hazır paketler [Releases](https://github.com/berzang/OtterFTP/releases) sayfasında, Python kurmak gerekmez.

| Sistem | Dosya | Açılışı |
|---|---|---|
| Windows | `OtterFTP-Windows.exe` | "Windows kişisel bilgisayarınızı korudu" çıkarsa *Ek bilgi* → *Yine de çalıştır* |
| Mac (M1 ve üstü) | `OtterFTP-Mac.zip` | Zip'i aç, programı çalıştır. Engellenirse *Sistem Ayarları → Gizlilik ve Güvenlik → Yine de Aç* |
| Linux | `OtterFTP-Linux.tar.gz` | `tar -xzf OtterFTP-Linux.tar.gz && ./OtterFTP` |

Mac'te macOS 14 veya üstü gerekir. Uyarılar, paketler ücretli bir geliştirici sertifikasıyla imzalanmadığı için çıkar.

## Kaynak koddan çalıştırma

Python 3.12 veya üstü gerekir.

**Linux / macOS**

Ubuntu ve Debian'da önce şu paket gerekir: `sudo apt install libxcb-cursor0`

```bash
git clone https://github.com/berzang/OtterFTP.git
cd OtterFTP
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python main.py
```

**Windows**

```bat
git clone https://github.com/berzang/OtterFTP.git
cd OtterFTP
py -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python main.py
```

## Sunucun yoksa

Programla gelen deneme sunucularını ayrı bir terminalde aç:

```bash
.venv/bin/python -m tools.run_servers
```

Windows'ta: `.venv\Scripts\python -m tools.run_servers`

Adres `127.0.0.1`, kullanıcı adı ve şifre `demo`:

| Protokol | Port |
|---|---|
| SFTP | 2222 |
| FTP | 2121 |
| FTPS | 2122 |
| WebDAV (HTTP) | 2180 |

Dosyalar proje içindeki `sandbox/files` klasöründe durur.

Örnek dosyaları, deneme sunucularını ve programı tek komutla açmak için:

```bash
.venv/bin/python -m tools.demo
```

## Dropbox

Protokol olarak Dropbox'ı seçip **Bağlan**'a bas, tarayıcıda izin ver. OtterFTP yalnızca Dropbox'ındaki
`Apps/testberzo` klasörünü görür.

## Testler

```bash
.venv/bin/python -m pytest
```

## Klasörler

| Klasör | İçinde ne var |
|---|---|
| `core` | Protokoller ve aktarım |
| `ui` | Pencereler ve tema |
| `storage` | Kayıtlı bağlantılar |
| `tools` | Deneme sunucuları |
| `tests` | Testler |
| `assets` | Görseller |

Kullanılanlar: PySide6, paramiko, keyring, certifi, pyftpdlib, pyOpenSSL, pytest
