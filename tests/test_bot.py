import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import app  # noqa: E402
from commands import Bot  # noqa: E402

NOW = datetime(2026, 12, 12, 9, 0, tzinfo=timezone.utc)  # TR 12:00


class FakeStore:
    def __init__(self):
        self.ann, self.exams, self.notes, self.rem, self.st = [], [], {}, [], {}
        self.cls, self.subs = [], {}

    def add_announcement(self, t): self.ann.append({"sk": "2026-12-12T09:00:00#a", "text": t})
    def latest_announcements(self, n): return list(reversed(self.ann))[:n]
    def add_exam(self, d, c): self.exams.append({"sk": f"{d}#x", "course": c})
    def upcoming_exams(self, today): return sorted([e for e in self.exams if e["sk"] >= today], key=lambda e: e["sk"])
    def add_note(self, u, t): self.notes.setdefault(u, []).append({"text": t})
    def list_notes(self, u, n): return self.notes.get(u, [])[:n]
    def clear_notes(self, u): return len(self.notes.pop(u, []))
    def add_reminder(self, due, cid, t): self.rem.append({"pk": "REMINDER", "sk": f"{due}#r", "chat_id": cid, "text": t})
    def due_reminders(self, now): return [r for r in self.rem if r["sk"] <= now + "#~"]
    def delete_reminder(self, it): self.rem.remove(it)
    def add_class(self, d, h, c, r=""): self.cls.append({"sk": f"{d}#{h}#x", "course": c, "room": r})
    def list_classes(self, day=None): return [c for c in self.cls if day is None or c["sk"].startswith(f"{day}#")]
    def clear_classes(self): n = len(self.cls); self.cls = []; return n
    def add_subscriber(self, cid, city): self.subs[str(cid)] = city
    def remove_subscriber(self, cid): return self.subs.pop(str(cid), None) is not None
    def list_subscribers(self): return [{"sk": k, "city": v} for k, v in self.subs.items()]
    def incr_stat(self, c): self.st[c] = self.st.get(c, 0) + 1
    def stats(self): return dict(self.st)


ADMIN, USER = 111, 222


def make_bot(fetch=None):
    s = FakeStore()
    return Bot(s, [str(ADMIN)], fetch_json=fetch or (lambda u: {}), now=lambda: NOW), s


def test_help_lists_commands():
    bot, _ = make_bot()
    out = bot.handle("/start", USER, USER)
    for c in ["/duyuru", "/sinav", "/hava", "/not", "/hatirlat", "/istatistik"]:
        assert c in out


def test_unknown_and_plain_text():
    bot, _ = make_bot()
    assert "Bilinmeyen" in bot.handle("/xyz", USER, USER)
    assert "/yardim" in bot.handle("merhaba", USER, USER)


def test_group_mention_suffix_is_stripped():
    bot, s = make_bot()
    bot.handle("/yardim@emir_bulut_ders_bot", USER, USER)
    assert s.st == {"yardim": 1}


def test_announcement_admin_only():
    bot, s = make_bot()
    assert "yöneticiler" in bot.handle("/duyuruekle Vize ertelendi", USER, USER)
    assert s.ann == []
    assert "eklendi" in bot.handle("/duyuruekle Vize ertelendi", ADMIN, ADMIN)
    assert "Vize ertelendi" in bot.handle("/duyuru", USER, USER)


def test_exam_days_left_and_past_hidden():
    bot, s = make_bot()
    bot.handle("/sinavekle 2026-12-20 Bulut Bilisim", ADMIN, ADMIN)
    bot.handle("/sinavekle 2026-12-01 Eski Ders", ADMIN, ADMIN)
    out = bot.handle("/sinav", USER, USER)
    assert "Bulut Bilisim (8 gün kaldı)" in out
    assert "Eski Ders" not in out
    assert "Kullanım" in bot.handle("/sinavekle yarin Ders", ADMIN, ADMIN)


def test_notes_are_per_user():
    bot, _ = make_bot()
    bot.handle("/not sut al", USER, USER)
    assert "sut al" in bot.handle("/notlar", USER, USER)
    assert "Hiç notun yok" in bot.handle("/notlar", ADMIN, ADMIN)
    assert "1 not silindi" in bot.handle("/notlar sil", USER, USER)


def test_reminder_validation_and_due():
    bot, s = make_bot()
    assert "Kullanım" in bot.handle("/hatirlat abc test", USER, USER)
    assert "1 dakika" in bot.handle("/hatirlat 0 test", USER, USER)
    assert "12:30" in bot.handle("/hatirlat 30 odev", USER, 999)
    assert s.due_reminders("2026-12-12T09:29:00") == []
    assert len(s.due_reminders("2026-12-12T09:30:00")) == 1


def test_weather_formats_and_handles_errors():
    def fetch(url):
        if "geocoding" in url:
            return {"results": [{"name": "Ankara", "latitude": 39.9, "longitude": 32.8}]}
        return {"current": {"temperature_2m": 4.5, "relative_humidity_2m": 70,
                            "wind_speed_10m": 12.0, "weather_code": 3}}
    bot, _ = make_bot(fetch)
    out = bot.handle("/hava Ankara", USER, USER)
    assert "Ankara: 4.5°C, kapalı" in out

    def boom(url):
        raise OSError("down")
    bot2, _ = make_bot(boom)
    assert "ulaşılamıyor" in bot2.handle("/hava Ankara", USER, USER)

    bot3, _ = make_bot(lambda u: {"results": []})
    assert "bulunamadı" in bot3.handle("/hava Xyzabc", USER, USER)


def test_stats():
    bot, _ = make_bot()
    bot.handle("/yardim", USER, USER)
    bot.handle("/yardim", USER, USER)
    bot.handle("/not a", USER, USER)
    out = bot.handle("/istatistik", USER, USER)
    assert "/yardim: 2" in out and "Toplam" in out


# ---------- Lambda handler ----------
def _event(text, secret="s3cret-s3cret-123"):
    body = {"message": {"text": text, "from": {"id": USER}, "chat": {"id": USER}}}
    return {"headers": {"X-Telegram-Bot-Api-Secret-Token": secret}, "body": json.dumps(body)}


def test_webhook_rejects_wrong_secret(monkeypatch):
    monkeypatch.setenv("WEBHOOK_SECRET", "s3cret-s3cret-123")
    sent = []
    r = app.webhook_handler(_event("/yardim", "wrong"), None, store=FakeStore(),
                            sender=lambda c, t: sent.append(t))
    assert r["statusCode"] == 401 and sent == []


def test_webhook_replies(monkeypatch):
    monkeypatch.setenv("WEBHOOK_SECRET", "s3cret-s3cret-123")
    sent = []
    r = app.webhook_handler(_event("/yardim"), None, store=FakeStore(),
                            sender=lambda c, t: sent.append((c, t)))
    assert r["statusCode"] == 200
    assert sent[0][0] == USER and "/hava" in sent[0][1]


def test_reminder_handler_sends_and_deletes():
    s = FakeStore()
    s.add_reminder("2000-01-01T00:00:00", 5, "eski")
    s.add_reminder("2999-01-01T00:00:00", 5, "gelecek")
    sent = []
    r = app.reminder_handler({}, None, store=s, sender=lambda c, t: sent.append(t))
    assert r["sent"] == 1 and "eski" in sent[0]
    assert len(s.rem) == 1


def test_turkish_letters_in_command_names():
    bot, s = make_bot()
    assert "eklendi" in bot.handle("/SINAVEKLE 2026-12-20 Bulut", ADMIN, ADMIN)
    assert "Bulut" in bot.handle("/sınav", USER, USER)
    assert "hatırlatacağım" in bot.handle("/hatırlat 5 test", USER, USER)
    assert "İstatistik" not in bot.handle("/İstatistik", USER, USER)  # komut olarak çalışır
    assert s.st["istatistik"] == 1

def test_bench_mode_does_not_count_stats_or_send():
    s = FakeStore()
    sent = []
    r = app.webhook_handler({"bench": True, "text": "/sinav"}, None, store=s,
                            sender=lambda c, t: sent.append(t))
    assert "duration_ms" in r and s.st == {} and sent == []


def test_log_uses_normalized_command(monkeypatch, caplog):
    import logging
    monkeypatch.setenv("WEBHOOK_SECRET", "s3cret-s3cret-123")
    with caplog.at_level(logging.INFO):
        app.webhook_handler(_event("/Sınav@emir_bulut_ders_bot"), None, store=FakeStore(),
                            sender=lambda c, t: None)
    assert '"command": "/sinav"' in caplog.text


# NOW = 2026-12-12 Cumartesi (TR)
def test_schedule_add_list_today():
    bot, s = make_bot()
    assert "yöneticiler" in bot.handle("/dersekle Pazartesi 09:00 Bulut", USER, USER)
    assert "Kullanım" in bot.handle("/dersekle Funday 09:00 Bulut", ADMIN, ADMIN)
    assert "Kullanım" in bot.handle("/dersekle Pzt 25:00 Bulut", ADMIN, ADMIN)
    out = bot.handle("/dersekle çarşamba 13:30 Bulut Bilişim [D-201]", ADMIN, ADMIN)
    assert "Çarşamba 13:30 Bulut Bilişim (D-201)" in out
    bot.handle("/dersekle cmt 9:00 Lab", ADMIN, ADMIN)
    prog = bot.handle("/program", USER, USER)
    assert prog.index("Çarşamba") < prog.index("Cumartesi") and "09:00 Lab" in prog
    assert "09:00 Lab" in bot.handle("/bugün", USER, USER)
    assert "2 ders silindi" in bot.handle("/programsil", ADMIN, ADMIN)
    assert "ders yok" in bot.handle("/bugun", USER, USER)


def test_subscribe_and_digest():
    def fetch(url):
        if "geocoding" in url:
            return {"results": [{"name": "Samsun", "latitude": 41.3, "longitude": 36.3}]}
        return {"current": {"temperature_2m": 8, "relative_humidity_2m": 80,
                            "wind_speed_10m": 10, "weather_code": 61}}
    bot, s = make_bot(fetch)
    assert "Abone oldun" in bot.handle("/abone Samsun", USER, 555)
    bot.handle("/sinavekle 2026-12-15 Bulut", ADMIN, ADMIN)
    bot.handle("/sinavekle 2027-01-30 Uzak", ADMIN, ADMIN)
    bot.handle("/duyuruekle Final 25 Aralik", ADMIN, ADMIN)
    d = bot.daily_digest("Samsun")
    assert "Bulut - 3 gün" in d and "Uzak" not in d
    assert "Final 25 Aralik" in d and "Samsun: 8°C, hafif yağmur" in d

    sent = []
    r = app.digest_handler({}, None, store=s, sender=lambda c, t: sent.append((c, t)))
    assert r["sent"] == 1 and sent[0][0] == 555
    assert "çıktın" in bot.handle("/aboneiptal", USER, 555)
    assert "Zaten" in bot.handle("/aboneiptal", USER, 555)


def test_hatatest_is_caught_and_logged(monkeypatch, caplog):
    import logging
    monkeypatch.setenv("WEBHOOK_SECRET", "s3cret-s3cret-123")
    monkeypatch.setenv("ADMIN_IDS", str(USER))
    sent = []
    with caplog.at_level(logging.INFO):
        r = app.webhook_handler(_event("/hatatest"), None, store=FakeStore(),
                                sender=lambda c, t: sent.append(t))
    assert r["statusCode"] == 200  # Telegram tekrar denemesin
    assert "BOT_ERROR" in caplog.text and "hata oldu" in sent[0]
