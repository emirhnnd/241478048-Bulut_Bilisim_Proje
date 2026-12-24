# Serverless Telegram Ders Botu

[![CI](https://github.com/emirhnnd/241478048-Bulut_Bilisim_Proje/actions/workflows/ci.yml/badge.svg)](https://github.com/emirhnnd/241478048-Bulut_Bilisim_Proje/actions/workflows/ci.yml)

Bulut Bilişim dersi final projesi, **Proje 13: Serverless sohbet botu**
Öğrenci no: 241478048 · Bot: [@emir_bulut_ders_bot](https://t.me/emir_bulut_ders_bot) · Bölge: AWS eu-north-1 (Stockholm)

## İçindekiler

1. [Amaç](#1-amaç)
2. [Mimari](#2-mimari)
3. [Kullanılan bulut servisleri](#3-kullanılan-bulut-servisleri)
4. [Bot komutları](#4-bot-komutları)
5. [Kod yapısı](#5-kod-yapısı)
6. [Kurulum](#6-kurulum)
7. [Güvenlik](#7-güvenlik)
8. [İzleme ve alarm](#8-izleme-ve-alarm)
9. [Ölçümler: cold start ve bellek](#9-ölçümler-cold-start-ve-bellek)
10. [Maliyet](#10-maliyet)
11. [Test ve CI](#11-test-ve-ci)
12. [Karşılaştığım sorunlar](#12-karşılaştığım-sorunlar)
13. [Sınırlar ve geliştirme fikirleri](#13-sınırlar-ve-geliştirme-fikirleri)
14. [Kaynakları silme](#14-kaynakları-silme)
15. [Ekran görüntüleri](#15-ekran-görüntüleri)
16. [Yapay zekâ kullanım beyanı](#16-yapay-zekâ-kullanım-beyanı)

---

## 1. Amaç

Projenin ödev tanımı şu: Telegram veya Discord'a bağlı, bulut fonksiyonlarıyla çalışan, ders duyurusu ve hava durumu gibi bilgiler veren bir bot. Beklenen çıktılar en az 5 komut ve botun sunucu açık kalmadan çalıştığının gösterilmesi.

Telegram'ı seçtim çünkü webhook kurulumu tek bir HTTP isteğiyle yapılıyor ve cevap için süre sınırı yok. Discord ise 3 saniye içinde cevap bekliyor; ilk ölçümlerimde cold start 5 saniyeyi geçtiği için bu sınır sorun çıkarırdı.

Sonuçta bot 17 komutla çalışıyor (12'si herkese, 5'i yöneticiye açık). Mesaj gelmediği sürece hiçbir sunucu ya da süreç çalışmıyor: her mesaj bir Lambda çağrısı başlatıyor, cevap verildikten sonra Lambda boşa çıkıyor.

## 2. Mimari

```mermaid
flowchart LR
    U[Telegram kullanıcısı] -->|mesaj| T[Telegram sunucuları]
    T -->|webhook POST + gizli başlık| G[API Gateway<br/>HTTP API]
    G --> W[Lambda<br/>WebhookFunction]
    W <--> D[(DynamoDB<br/>tek tablo)]
    W -->|ilk çağrıda| S[SSM Parameter Store<br/>şifreli token]
    W -->|/hava| M[Open-Meteo API]
    W -->|cevap| T

    E[EventBridge Scheduler] -->|her dakika| R[Lambda<br/>ReminderFunction]
    E -->|her gün 08:00| DG[Lambda<br/>DigestFunction]
    R <--> D
    DG <--> D
    R -->|hatırlatma| T
    DG -->|sabah özeti| T

    W -.->|loglar| L[CloudWatch Logs]
    L -.->|BOT_ERROR filtresi| A[CloudWatch Alarm]
    A -.-> N[SNS → e-posta]
```

Sistemde üç tetikleyici var:

- **Kullanıcı mesajı:** Telegram, mesajı API Gateway'e POST olarak gönderir. API Gateway, WebhookFunction'ı çağırır. Fonksiyon komutu işler, gerekiyorsa DynamoDB'ye yazar veya okur, cevabı Telegram API'sine gönderir.
- **Dakikalık zamanlayıcı:** EventBridge her dakika ReminderFunction'ı çağırır. Fonksiyon vakti gelmiş hatırlatıcıları DynamoDB'den sorgular, gönderir ve siler.
- **Sabah zamanlayıcısı:** EventBridge her gün 08:00'de (Europe/Istanbul) DigestFunction'ı çağırır. Fonksiyon abonelere günün derslerini, 7 gün içindeki sınavları, son duyuruları ve hava durumunu gönderir.

Tüm altyapı `template.yaml` dosyasında AWS SAM ile tanımlı. Konsolda elle oluşturduğum tek kaynak yok; `sam deploy` hepsini tek bir CloudFormation yığını olarak kuruyor.

## 3. Kullanılan bulut servisleri

| Servis | Projedeki görevi | Neden bu servis |
| --- | --- | --- |
| AWS Lambda (Python 3.12, arm64, 512 MB) | 3 fonksiyon: webhook, hatırlatıcı, sabah özeti | İstek başına çalışır, boşta ücret yok. arm64, x86'ya göre yaklaşık %20 daha ucuz. |
| Amazon API Gateway (HTTP API) | Telegram webhook adresi | REST API'ye göre daha basit ve ucuz; tek bir POST rotası yetiyor. |
| Amazon DynamoDB (on-demand) | Duyuru, sınav, not, ders, hatırlatıcı, abone, sayaç | Sunucusuz, istek başına ücret. Verilerde JOIN ihtiyacı yok, anahtar-değer erişim yeterli. |
| Amazon EventBridge Scheduler | Dakikalık ve günlük tetikleme | Saat dilimi destekliyor; 08:00'i UTC'ye çevirmek gerekmedi. |
| AWS Systems Manager Parameter Store | Bot token'ı ve webhook anahtarı (SecureString) | Standart parametreler ücretsiz; KMS ile şifreli. |
| Amazon CloudWatch (Logs, Dashboard, Alarm) | Loglar, 9 parçalı pano, 2 alarm | Lambda logları zaten buraya düşüyor. |
| Amazon SNS | Alarm e-postası | CloudWatch Alarm'ın doğrudan kullandığı bildirim servisi. |
| AWS CloudFormation / SAM | Altyapının koddan kurulması | Tekrar kurulabilir, tek komutla silinebilir. |
| GitHub Actions | Her push'ta test ve şablon kontrolü | Repo zaten GitHub'da. |

### Veri modeli

Tek bir DynamoDB tablosu kullanıyorum. `pk` (bölüm anahtarı) kaydın türünü, `sk` (sıralama anahtarı) sıralamayı belirliyor:

| pk | sk | Diğer alanlar | Neden bu sk |
| --- | --- | --- | --- |
| `ANNOUNCEMENT` | `<zaman>#<id>` | text | Ters sırayla sorgulayınca en yeni duyurular gelir |
| `EXAM` | `<YYYY-AA-GG>#<id>` | course | `sk >= bugün` ile geçmiş sınavlar elenir |
| `NOTE#<kullanıcı>` | `<zaman>#<id>` | text | Her kullanıcının notları ayrı bölümde |
| `CLASS` | `<gün 1-7>#<SS:DD>#<id>` | course, room | `begins_with(gün)` ile o günün dersleri sıralı gelir |
| `REMINDER` | `<vade zamanı>#<id>` | chat_id, text | `sk <= şimdi` ile vakti gelenler tek sorguda bulunur |
| `SUBSCRIBER` | `<chat_id>` | city | Abone listesi |
| `STAT` | `<komut>` | count | `ADD` ile atomik sayaç |

Hiçbir işlem tablo taraması (Scan) yapmıyor; hepsi Query. Tablo büyüse de hatırlatıcı fonksiyonu yalnızca vakti gelen kayıtları okuyor.

## 4. Bot komutları

| Komut | Açıklama | Yetki |
| --- | --- | --- |
| `/yardim`, `/start` | Komut listesi | Herkes |
| `/duyuru` | Son 5 duyuru | Herkes |
| `/sinav` | Yaklaşan sınavlar ve kalan gün | Herkes |
| `/program` | Haftalık ders programı | Herkes |
| `/bugun` | Bugünkü dersler | Herkes |
| `/hava <şehir>` | Anlık sıcaklık, nem, rüzgâr (Open-Meteo) | Herkes |
| `/not <metin>` | Kişisel not ekler | Herkes |
| `/notlar` | Notları listeler; `/notlar sil` temizler | Herkes |
| `/hatirlat <dakika> <metin>` | Belirtilen dakika sonra mesaj gönderir (1 dk – 1 hafta) | Herkes |
| `/abone <şehir>` | Her sabah 08:00'de günlük özet | Herkes |
| `/aboneiptal` | Sabah özetini durdurur | Herkes |
| `/istatistik` | Komut kullanım sayıları | Herkes |
| `/duyuruekle <metin>` | Duyuru ekler | Yönetici |
| `/sinavekle <YYYY-AA-GG> <ders>` | Sınav ekler | Yönetici |
| `/dersekle <gün> <SS:DD> <ders> [derslik]` | Ders programına ekler | Yönetici |
| `/programsil` | Ders programını temizler | Yönetici |
| `/hatatest` | Kasıtlı hata üretir (alarm testi için) | Yönetici |

Komut adları Türkçe harflerle ve büyük harfle de yazılabiliyor: `/sınav`, `/Hatırlat`, `/BUGÜN` aynı komuta gidiyor. Grup sohbetlerindeki `/sinav@emir_bulut_ders_bot` biçimi de destekleniyor. Yönetici, Telegram kullanıcı ID'si `AdminIds` parametresinde olan kişidir.

## 5. Kod yapısı

```
serverless-telegram-bot/
├── template.yaml          # Tüm AWS altyapısı (SAM)
├── deploy.ps1             # Token'ı gizli sorar, SSM'e yazar, deploy eder, webhook'u kurar
├── src/
│   ├── app.py             # Lambda giriş noktaları: webhook, hatırlatıcı, sabah özeti
│   ├── commands.py        # Komut mantığı (AWS'den bağımsız, test edilebilir)
│   └── store.py           # DynamoDB erişimi
├── tests/test_bot.py      # 18 birim testi
├── bench/                 # Cold start ölçüm betiği, sonuçlar, grafikler
└── .github/workflows/ci.yml
```

`commands.py` içindeki `Bot` sınıfı veritabanını ve HTTP isteklerini dışarıdan alıyor. Bu sayede testlerde gerçek DynamoDB yerine bellekteki sahte bir nesne, gerçek hava durumu API'si yerine sabit bir cevap veriyorum. Testler internet bağlantısı ve AWS hesabı olmadan 1 saniyenin altında çalışıyor.

Webhook fonksiyonunun akışı (`src/app.py`):

1. Gelen isteğin `X-Telegram-Bot-Api-Secret-Token` başlığını SSM'deki anahtarla `hmac.compare_digest` ile karşılaştırır. Uymazsa 401 döner.
2. Gövdedeki Telegram mesajını ayrıştırır; metin yoksa (fotoğraf, çıkartma) 200 dönüp çıkar.
3. `Bot.handle()` ile komutu işler. Hata olursa yakalar, `BOT_ERROR` loglar, kullanıcıya kısa bir hata mesajı gönderir ve yine 200 döner. 200 dönmesinin sebebi: Telegram 2xx dışındaki cevaplarda aynı mesajı tekrar tekrar gönderiyor.
4. Komut adı, cold start bilgisi ve süreyle birlikte JSON formatında bir log satırı yazar. Panodaki tablolar bu satırlardan üretiliyor.

## 6. Kurulum

Gereksinimler: AWS hesabı, AWS CLI v2, AWS SAM CLI, Python 3.12+, BotFather'dan alınmış bir bot token'ı.

```powershell
git clone https://github.com/emirhnnd/241478048-Bulut_Bilisim_Proje.git
cd 241478048-Bulut_Bilisim_Proje
aws login
.\deploy.ps1 -AdminIds <telegram_kullanici_id> -AlertEmail <e-posta>
```

`deploy.ps1` sırasıyla şunları yapıyor:

1. Token'ı ekranda göstermeden sorar.
2. Rastgele 32 karakterlik bir webhook anahtarı üretir.
3. Token'ı ve anahtarı SSM Parameter Store'a SecureString olarak yazar.
4. `sam deploy` ile yığını kurar.
5. Telegram'ın `setWebhook` API'sini, API Gateway adresi ve anahtarla çağırır.
6. `setMyCommands` ile Telegram'daki `/` menüsünü doldurur.

Kurulumdan sonra AWS'den gelen SNS onay e-postasındaki bağlantıya tıklamak gerekiyor; tıklanmazsa alarm e-postaları gelmiyor.

Testleri yerelde çalıştırmak için:

```powershell
pip install pytest
python -m pytest -q
```

## 7. Güvenlik

| Risk | Önlem |
| --- | --- |
| Token'ın sızması | Token kodda, repoda veya Lambda ortam değişkenlerinde yok. SSM Parameter Store'da KMS ile şifreli duruyor. Lambda ilk çağrıda okuyup bellekte tutuyor. CI her push'ta kodda token biçiminde bir metin arıyor. |
| Webhook adresine sahte istek | Telegram her istekte `setWebhook` sırasında verdiğim gizli başlığı gönderiyor. Başlık uymazsa fonksiyon hiçbir işlem yapmadan 401 dönüyor. Karşılaştırma zamanlama saldırısına karşı `hmac.compare_digest` ile yapılıyor. |
| Yetkisiz veri girişi | Ekleme ve silme komutları yalnızca `AdminIds` listesindeki kullanıcılarla çalışıyor. |
| Fazla yetkili IAM rolü | Her Lambda'nın rolü yalnızca kendi tablosuna (`DynamoDBCrudPolicy`) ve `/telegram-ders-botu/*` parametrelerine (`SSMParameterReadPolicy`) erişebiliyor. |
| Kötü niyetli uzun girdiler | Duyuru 500, not 500, ders adı 100, hatırlatma metni 300 karakterle kesiliyor. Hatırlatma süresi 1 dakika ile 1 hafta arasında olmalı. |
| Başkalarının notlarını görme | Notlar `NOTE#<kullanıcı ID>` bölümünde; bir kullanıcı yalnızca kendi bölümünü sorgulayabiliyor. |

Lambda ilk çağrıda SSM'den okuduğu anahtarı bellekte tuttuğu için, yeni bir deploy anahtarı değiştirirse açık kalan bir Lambda eski anahtarla istekleri reddedebilirdi. Bunu önlemek için anahtar uymadığında önbelleği bir kez temizleyip SSM'den tekrar okuyorum.

## 8. İzleme ve alarm

**CloudWatch panosu** (`telegram-ders-botu-pano`) şablonun bir parçası olarak kuruluyor ve 9 parçadan oluşuyor: çağrı sayısı, süre (ortalama, p95, maksimum), hata ve kısıtlama sayısı, API Gateway istekleri ve 4xx/5xx, eş zamanlı çalışan Lambda sayısı, DynamoDB okuma/yazma, loglardan cold start ve sıcak çağrı tablosu, en çok kullanılan komutlar, alarm durumu.

"Eş zamanlı çalışan Lambda" grafiği mesaj yokken 0, mesaj gelince 1 gösteriyor. Botun sunucu açık kalmadan çalıştığını en doğrudan bu grafik gösteriyor.

**Alarm zinciri:**

1. Bir komut hata verirse `app.py` logda `BOT_ERROR` satırı yazar.
2. CloudWatch Logs metrik filtresi bu satırları `TelegramDersBotu/BotErrors` metriğine sayar.
3. `telegram-ders-botu-komut-hatasi` alarmı, 1 dakikada 1 veya daha fazla hata görürse ALARM durumuna geçer.
4. Alarm SNS konusuna mesaj atar, SNS e-posta gönderir. Hata geçince "OK" e-postası da geliyor.

İkinci alarm (`telegram-ders-botu-lambda-hatasi`), üç Lambda'nın `Errors` metriğini topluyor ve fonksiyonun kendisi çöktüğünde (zaman aşımı, bellek yetersizliği gibi) tetikleniyor.

`/hatatest` komutuyla test ettim: komut 21:49:33'te yazıldı, alarm 21:50:53'te ALARM durumuna geçti ve e-posta geldi. Hatadan e-postaya geçen süre yaklaşık 1,5 dakika.

## 9. Ölçümler: cold start ve bellek

Botu ilk kurduğumda Lambda belleği 128 MB'tı ve ilk mesaja cevap 5,5 saniye sürüyordu. Sonraki mesajlar 160–640 ms'de geliyordu. Farkın sebebi cold start: Lambda bir süre çağrılmazsa çalışma ortamı kapatılıyor ve bir sonraki istek yeni bir ortam açıyor. Bu ilk istekte Python başlıyor, `boto3` kütüphanesi yükleniyor ve DynamoDB bağlantısı kuruluyor.

Lambda'da işlemci gücü bellekle orantılı verildiği için belleği değiştirip ölçmeye karar verdim.

**Yöntem** (`bench/bench.ps1`):

- 4 bellek boyutu: 128, 256, 512, 1024 MB
- Her boyutta 5 tur. Her turda ortam değişkenine rastgele bir değer yazarak yeni bir çalışma ortamı açılmasını zorladım, sonra 1 cold ve 5 sıcak çağrı yaptım. Toplam 120 çağrı.
- Çağrılar Lambda'ya doğrudan yapıldı; ölçüm modunda bot gerçek komut yolunu (`/sinav`, DynamoDB sorgusu dahil) çalıştırıyor ama Telegram'a mesaj göndermiyor ve istatistik sayaçlarına yazmıyor.
- Süreler CloudWatch'un `REPORT` satırından alındı: cold start için `Init Duration + Duration`, sıcak çağrı için `Duration`.

**Sonuçlar:**

| Bellek | Cold start ortalaması (± std) | Sıcak ortalama | Sıcak p95 | 1 milyon istek maliyeti |
| --- | --- | --- | --- | --- |
| 128 MB | 5382 ms (± 248) | 57 ms | 76 ms | $0,30 |
| 256 MB | 2465 ms (± 59) | 16 ms | 27 ms | $0,26 |
| 512 MB | 1198 ms (± 29) | 11 ms | 12 ms | $0,28 |
| 1024 MB | 663 ms (± 48) | 12 ms | 14 ms | $0,36 |

![Bellek boyutuna göre cold start](bench/cold_start.png)

![Soğuk ve sıcak çağrı süreleri](bench/warm.png)

**Yorum:**

- Bellek her iki katına çıktığında cold start yaklaşık yarıya iniyor. İşin çoğu işlemciye bağlı (Python ve boto3'ün yüklenmesi).
- Sıcak çağrılarda 256 MB'tan sonra fark kalmıyor; süreyi artık DynamoDB'nin ağ gecikmesi belirliyor.
- Maliyet bellekle doğrusal artmıyor, çünkü iş daha kısa sürüyor ve süre başına ödeniyor. 128 MB ile 512 MB arasında 1 milyon istekte 2 sentlik fark var.
- **512 MB'ı seçtim:** Cold start 1,2 saniyeye iniyor ve 1024 MB'a göre daha ucuz. 1024 MB cold start'ı 0,5 saniye daha kısaltıyor ama maliyeti %30 artırıyor.

Token'ı SSM'e taşıdıktan sonra canlı botta cold start yaklaşık 1,5 saniye ölçüldü. Aradaki 300 ms, ilk çağrıda SSM'den şifreli parametrenin okunması. Bu gecikme yalnızca cold start'ta oluyor; sıcak çağrılarda token bellekten geliyor.

## 10. Maliyet

Bu projenin AWS faturası şu ana kadar $0. Hesapta "zero spend" bütçe uyarısı kurulu; 1 sentlik harcama bile e-posta gönderiyor.

Aylık tahmin, günde 300 mesaj (ayda yaklaşık 9.000 webhook çağrısı) varsayımıyla:

| Kalem | Aylık kullanım | Ücretsiz katman | Ücretsiz katman olmadan |
| --- | --- | --- | --- |
| Lambda webhook | 9.000 çağrı × ~0,1 sn × 0,5 GB | 1M istek, 400.000 GB-sn | < $0,01 |
| Lambda hatırlatıcı | 43.200 çağrı (dakikada 1) × ~0,05 sn × 0,5 GB | aynı kotadan | ~$0,02 |
| Lambda sabah özeti | 30 çağrı | aynı kotadan | < $0,01 |
| API Gateway HTTP API | 9.000 istek | — | ~$0,01 |
| DynamoDB on-demand | ~60.000 okuma/yazma birimi | 25 GB depolama | ~$0,05 |
| CloudWatch | 1 pano, 2 alarm, ~50 MB log | 3 pano, 10 alarm, 5 GB log | $0 |
| SSM, SNS, EventBridge | çok düşük | ücretsiz kotada | $0 |
| **Toplam** | | **$0** | **~$0,10** |

Aynı botu 7/24 açık en küçük sanal makinede (EC2 t4g.nano) çalıştırmak, istek olsun olmasın ayda yaklaşık $3,07 tutardı; buna işletim sistemi güncellemeleri ve sunucu bakımı da eklenirdi. Bu kullanım düzeyinde serverless yaklaşık 30 kat ucuz.

En pahalı kalem dakikalık hatırlatıcı fonksiyonu, çünkü hatırlatıcı olmasa da her dakika çalışıyor. Daha büyük ölçekte her hatırlatıcı için EventBridge Scheduler'da tek seferlik bir zamanlama oluşturmak bu sabit maliyeti kaldırır.

## 11. Test ve CI

`tests/test_bot.py` içinde 18 birim testi var. Kapsadıkları:

- Her komutun normal çalışması ve hatalı girdilerde kullanım mesajı vermesi
- Yönetici komutlarının yetkisiz kullanıcıyı reddetmesi
- Notların kullanıcıya özel olması
- Hatırlatıcının vaktinden önce gönderilmemesi
- Hava durumu servisi çöktüğünde ve şehir bulunamadığında bot'un çökmemesi
- Türkçe harfli ve büyük harfli komutların doğru komuta gitmesi
- Webhook'un yanlış gizli başlığı reddetmesi
- Ölçüm modunun Telegram'a mesaj göndermemesi ve sayaçlara yazmaması
- `/hatatest`'in yakalanıp `BOT_ERROR` olarak loglanması ve 200 dönmesi
- Sabah özetinin yalnızca 7 gün içindeki sınavları içermesi

GitHub Actions (`.github/workflows/ci.yml`) her push ve pull request'te üç adım çalıştırıyor: testler (Python 3.12, Lambda ile aynı sürüm), `cfn-lint` ile şablon kontrolü, kodda token biçiminde metin taraması. Deploy otomatik değil; AWS erişimini GitHub'a vermek ek bir IAM rolü (OIDC) gerektirdiği için deploy'u yerelden `deploy.ps1` ile yapıyorum.

## 12. Karşılaştığım sorunlar

| Sorun | Sebep | Çözüm |
| --- | --- | --- |
| AWS kayıt formunda adres kabul edilmedi | Adres öneri kutusu Türkiye adreslerini bulamıyor | Başka bir kayıtlı adresle kayıt tamamlandı |
| Frankfurt bölgesi kullanılamadı | Free plan hesabı tek bir ana bölgeye (eu-north-1) bağlı, diğer bölgelerde servisler kapalı | Tüm proje Stockholm'e (eu-north-1) kuruldu |
| İlk mesaj 5,5 saniye sürdü | 128 MB bellekte cold start | Ölçerek 512 MB'a çıkarıldı (Bölüm 9) |
| `/sınavekle` "bilinmeyen komut" dedi | Komut eşleşmesi ASCII harflerle yapılıyordu | Komut adı Türkçe harflerden ASCII'ye çevrilerek eşleşiyor |
| Ölçümden sonra `/istatistik` yanlış sayılar gösterdi | 120 ölçüm çağrısı sayaçlara yazıldı | Sayaçlar sıfırlandı, ölçüm modu sayaçlara yazmayacak şekilde değiştirildi, testi eklendi |
| Ölçüm CSV'si okunamadı | Türkçe Windows'ta ondalık ayıracı virgül | Analiz betiği iki biçimi de okuyor |
| Panoda `/sinav` ve `/sınav` ayrı satır | Log, komutu yazıldığı haliyle kaydediyordu | Loga normalize edilmiş komut adı yazılıyor |
| Genel konsol linki "Bad request" verdi | Free plan hesabının konsolu hesaba özel bir alan adında | Konsola hesabın kendi adresinden ya da arama çubuğundan gidiliyor |

## 13. Sınırlar ve geliştirme fikirleri

- **Saat dilimi sabit:** Bot UTC+3 kullanıyor. Türkiye yaz saati uygulamadığı için sorun değil, başka ülkelerden kullanımda kullanıcı başına saat dilimi gerekir.
- **Yönetici listesi parametrede:** Yönetici eklemek için yeniden deploy gerekiyor. DynamoDB'de bir yönetici tablosu ve `/yoneticiekle` komutu bunu kaldırır.
- **Dakikalık hatırlatıcı taraması:** Bölüm 10'da anlattığım gibi, her hatırlatıcı için tek seferlik zamanlama daha verimli olur.
- **Otomatik deploy yok:** GitHub Actions'a OIDC ile AWS rolü verilerek main'e her push'ta deploy yapılabilir.
- **Discord desteği:** `commands.py` platformdan bağımsız. Discord için yalnızca imza doğrulaması (Ed25519) ve 3 saniye sınırı için ertelenmiş cevap yapan yeni bir giriş fonksiyonu yazmak yeterli.

## 14. Kaynakları silme

```powershell
sam delete --stack-name telegram-ders-botu --region eu-north-1
aws ssm delete-parameters --region eu-north-1 --names /telegram-ders-botu/token /telegram-ders-botu/webhook-secret
```

İlk komut yığındaki tüm kaynakları (Lambda, API Gateway, DynamoDB, pano, alarmlar, SNS, loglar) siler. SSM parametreleri yığının dışında oluşturulduğu için ikinci komutla ayrıca siliniyor. Son olarak BotFather'da `/deletebot` ile bot kapatılabilir.

## 15. Ekran görüntüleri

Görüntüler 22 Aralık 2026'da alındı. Hesap bilgileri görünmesin diye kırpıldı.

**Telegram'da komutlar ve botun cevapları**

<img src="docs/screenshots/telegram.png" alt="Telegram'da komutlar ve botun cevapları" width="620">

**Üç Lambda fonksiyonu**

![Üç Lambda fonksiyonu](docs/screenshots/lambda.png)

**DynamoDB tablosundaki kayıtlar**

![DynamoDB tablosundaki kayıtlar](docs/screenshots/dynamodb.png)

**SSM parametreleri; ikisi de SecureString, değerleri görünmüyor**

![SSM parametreleri; ikisi de SecureString, değerleri görünmüyor](docs/screenshots/ssm.png)

**CloudWatch panosu, son iki hafta**

![CloudWatch panosu, son iki hafta](docs/screenshots/dashboard.png)

**/hatatest sonrası gelen alarm e-postası**

![/hatatest sonrası gelen alarm e-postası](docs/screenshots/alarm-email.png)

**CloudFormation yığınındaki kaynakların bir bölümü (toplam 23)**

![CloudFormation yığınındaki kaynakların bir bölümü (toplam 23)](docs/screenshots/cloudformation.png)

**Harcama özeti: $0.00**

![Harcama özeti: $0.00](docs/screenshots/billing.png)

**GitHub Actions çalışmaları**

<img src="docs/screenshots/github-actions.png" alt="GitHub Actions çalışmaları" width="380">

## 16. Commit Hakkında Ek Not

Çalışma takvimi: Botun geliştirilmesi, AWS kurulumu, testler ve ölçümler 7-12 Aralık 2026'da yoğun bir çalışmayla yapıldı. Konsol ekran görüntüleri 22 Aralık'ta alındı; video ve rapor 24 Aralık'ta tamamlandı.Commitlerinin çoğunluğu 12 Aralıkta yapıldı.

## 17. Yapay zekâ kullanım beyanı

Bu projede Anthropic'in Claude modelini (Claude Code aracı üzerinden) kullandım. Kullandığım yerler:

- **Kod:** Lambda fonksiyonlarının, SAM şablonunun, deploy ve ölçüm betiklerinin ve testlerin ilk sürümlerini Claude yazdı. Her değişikliği birlikte gözden geçirdik; komutları Telegram'da kendim denedim ve hataları bildirdim.
- **Kararlar:** Servis seçimleri (Lambda, DynamoDB, SSM), bellek boyutu ve hangi özelliklerin ekleneceği Claude'un önerileri ve ölçüm sonuçları üzerinden konuşularak verildi. Hangi ek özelliklerin (ders programı, sabah özeti, alarm) yapılacağını ben seçtim.
- **Ölçüm:** Ölçüm betiğini Claude yazdı ve çalıştırdı; sonuçlar bu rapordaki tablo ve grafiklerde ham haliyle (`bench/results.csv`) duruyor.
- **Rapor:** Bu README'nin taslağını Claude yazdı, ben okuyup düzenledim.


AWS hesabını açma, bot token'ını alma, giriş ve onay adımları ile geliştirme sırasındaki Telegram denemeleri benim tarafımdan yapıldı.
