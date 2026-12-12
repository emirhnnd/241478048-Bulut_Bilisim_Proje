"""Lambda giris noktalari.

webhook_handler : Telegram -> API Gateway -> bu fonksiyon (her mesajda bir kez calisir)
reminder_handler: EventBridge Scheduler her dakika tetikler, vakti gelen hatirlaticilari gonderir
"""
import hmac
import json
import logging
import os
import time
import urllib.request
from datetime import datetime, timezone

from commands import Bot, normalize_command
from store import DynamoStore

log = logging.getLogger()
log.setLevel(logging.INFO)

# Soguk baslatmada bir kez olusturulur, sicak cagrilarda yeniden kullanilir.
_COLD = True
_store = None


_secrets = {}


def get_secret(env_name, param_env):
    """Gizli degeri dondurur. Once ortam degiskenine (yerel test), yoksa SSM Parameter
    Store'a (SecureString, sifre cozulerek) bakar. Soguk baslatmada bir kez okunur."""
    if env_name in os.environ:
        return os.environ[env_name]
    if env_name not in _secrets:
        import boto3

        resp = boto3.client("ssm").get_parameter(Name=os.environ[param_env], WithDecryption=True)
        _secrets[env_name] = resp["Parameter"]["Value"]
    return _secrets[env_name]


def _get_store():
    global _store
    if _store is None:
        _store = DynamoStore()
    return _store


class _NoStats:
    """Olcum cagrilarinin /istatistik sayaclarini sisirmemesi icin sayac yazmayan sarmalayici."""

    def __init__(self, store):
        self._s = store

    def incr_stat(self, command):
        pass

    def __getattr__(self, name):
        return getattr(self._s, name)


def send_message(chat_id, text):
    url = f"https://api.telegram.org/bot{get_secret('TELEGRAM_TOKEN', 'TOKEN_PARAM')}/sendMessage"
    body = json.dumps({"chat_id": chat_id, "text": text}).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return r.status


def _header(event, name):
    for k, v in (event.get("headers") or {}).items():
        if k.lower() == name:
            return v
    return ""


def webhook_handler(event, context, store=None, sender=send_message):
    global _COLD
    started = time.perf_counter()
    cold, _COLD = _COLD, False

    # Olcum modu: yalnizca dogrudan Lambda Invoke ile cagrilabilir (API Gateway bu alani
    # olusturamaz). Gercek komut yolunu calistirir ama Telegram'a mesaj gondermez.
    if event.get("bench"):
        bot = Bot(_NoStats(store or _get_store()), [])
        bot.handle(event.get("text", "/istatistik"), 0, 0)
        return {"cold_start": cold, "duration_ms": round((time.perf_counter() - started) * 1000, 1)}

    # Sadece Telegram'dan gelen istekleri kabul et (setWebhook'ta verilen gizli baslik).
    got = _header(event, "x-telegram-bot-api-secret-token")
    expected = get_secret("WEBHOOK_SECRET", "SECRET_PARAM")
    if got and not hmac.compare_digest(got, expected) and _secrets:
        # Anahtar deploy ile yenilenmis olabilir: sicak ortamdaki onbellegi bir kez tazele.
        _secrets.clear()
        expected = get_secret("WEBHOOK_SECRET", "SECRET_PARAM")
    if not expected or not hmac.compare_digest(_header(event, "x-telegram-bot-api-secret-token"), expected):
        return {"statusCode": 401, "body": "unauthorized"}

    try:
        update = json.loads(event.get("body") or "{}")
    except json.JSONDecodeError:
        return {"statusCode": 400, "body": "bad json"}

    msg = update.get("message") or update.get("edited_message")
    if not msg or "text" not in msg:
        return {"statusCode": 200, "body": "ignored"}

    bot = Bot(store or _get_store(), os.environ.get("ADMIN_IDS", "").split(","))
    try:
        reply = bot.handle(msg["text"], msg["from"]["id"], msg["chat"]["id"])
    except Exception:
        # 200 donulur ki Telegram ayni mesaji tekrar tekrar gondermesin. "BOT_ERROR"
        # satiri CloudWatch metrik filtresiyle sayilir ve alarm -> SNS e-posta tetikler.
        log.exception("BOT_ERROR komut islenirken hata")
        reply = "Beklenmeyen bir hata oldu, yöneticiye bildirildi."
    if reply:
        sender(msg["chat"]["id"], reply)

    # CloudWatch Logs Insights ile cold start / sure analizi icin yapilandirilmis log.
    log.info(json.dumps({
        "event": "command",
        "command": "/" + normalize_command(msg["text"].split(" ")[0].split("@")[0].lstrip("/")),
        "cold_start": cold,
        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
    }))
    return {"statusCode": 200, "body": "ok"}


def reminder_handler(event, context, store=None, sender=send_message):
    store = store or _get_store()
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    sent = 0
    for item in store.due_reminders(now):
        try:
            sender(int(item["chat_id"]), "⏰ Hatırlatma: " + item["text"])
            sent += 1
        except Exception:
            log.exception("hatirlatma gonderilemedi")
        store.delete_reminder(item)
    log.info(json.dumps({"event": "reminders", "sent": sent}))
    return {"sent": sent}


def digest_handler(event, context, store=None, sender=send_message):
    """EventBridge her sabah 08:00 (Europe/Istanbul) tetikler; abonelere gunluk ozet gonderir."""
    store = store or _get_store()
    bot = Bot(store, [])
    sent = 0
    for sub in store.list_subscribers():
        try:
            sender(int(sub["sk"]), bot.daily_digest(sub.get("city") or "Ankara"))
            sent += 1
        except Exception:
            log.exception("BOT_ERROR ozet gonderilemedi")
    log.info(json.dumps({"event": "digest", "sent": sent}))
    return {"sent": sent}
