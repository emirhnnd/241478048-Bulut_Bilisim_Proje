# Serverless Telegram Ders Botu

[![CI](https://github.com/emirhnnd/241478048-Bulut_Bilisim_Proje/actions/workflows/ci.yml/badge.svg)](https://github.com/emirhnnd/241478048-Bulut_Bilisim_Proje/actions/workflows/ci.yml)

Bulut Bilişim dersi final projesi — **Proje 13: Serverless sohbet botu**
Öğrenci no: 241478048

Telegram'a bağlı, tamamen sunucusuz (serverless) çalışan bir ders asistanı botu.
Bot: [@emir_bulut_ders_bot](https://t.me/emir_bulut_ders_bot)

> Bu README ilerleyen günlerde proje raporuna (amaç, mimari, kurulum, ölçümler, maliyet) dönüşecek.

## Mimari (özet)

```
Telegram ──webhook──▶ API Gateway (HTTP API) ──▶ Lambda: WebhookFunction ──▶ DynamoDB
                                                         │
                                                         └──▶ Open-Meteo (hava durumu)
EventBridge Scheduler (dakikada 1) ──▶ Lambda: ReminderFunction ──▶ DynamoDB ──▶ Telegram
```

Mesaj gelmediği sürece hiçbir sunucu çalışmaz; Lambda yalnızca istek geldiğinde başlar.

## Komutlar

| Komut | Açıklama |
|---|---|
| `/yardim` | Komut listesi |
| `/duyuru` | Son ders duyuruları |
| `/sinav` | Yaklaşan sınavlar ve kalan gün |
| `/hava <şehir>` | Anlık hava durumu |
| `/not <metin>`, `/notlar` | Kişisel notlar (`/notlar sil`) |
| `/hatirlat <dk> <metin>` | Zamanlanmış hatırlatıcı |
| `/istatistik` | Komut kullanım sayıları |
| `/duyuruekle`, `/sinavekle` | Yalnızca yönetici |

## Kurulum

Gereksinimler: AWS hesabı, AWS CLI (`aws login`), AWS SAM CLI, BotFather'dan alınmış bot token'ı.

```powershell
.\deploy.ps1 -AdminIds <telegram_kullanici_id>
```

Betik token'ı gizli olarak sorar, SAM ile yığını kurar, Telegram webhook'unu gizli başlıkla ayarlar.

Silmek için: `sam delete --stack-name telegram-ders-botu --region eu-north-1`

## Testler

```powershell
python -m pytest -q
```
