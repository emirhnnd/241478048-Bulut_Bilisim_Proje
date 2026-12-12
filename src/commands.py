"""Bot komutları. Saf mantık: depolama (store) ve HTTP (fetch_json) dışarıdan verilir,
böylece testlerde sahte nesnelerle çalıştırılabilir."""
import json
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

TR = timezone(timedelta(hours=3))  # Türkiye saati (UTC+3, yaz saati yok)

# Komut adlarında Türkçe harfleri ASCII karşılığına çevir: /sınavekle -> sinavekle
_TR_MAP = str.maketrans("ıİşŞğĞüÜöÖçÇ", "iisSgGuUoOcC")


def normalize_command(raw):
    return raw.translate(_TR_MAP).lower()


HELP = (
    "Merhaba! Ben Bulut Ders Botu. Komutlar:\n"
    "/duyuru - son ders duyuruları\n"
    "/sinav - yaklaşan sınavlar ve kalan gün\n"
    "/hava <şehir> - anlık hava durumu (ör. /hava Ankara)\n"
    "/not <metin> - kişisel not ekle\n"
    "/notlar - notlarını listele (/notlar sil ile temizle)\n"
    "/hatirlat <dakika> <metin> - hatırlatıcı kur\n"
    "/program - haftalık ders programı\n"
    "/bugun - bugünkü dersler\n"
    "/abone <şehir> - her sabah 08:00'de günlük özet al (/aboneiptal ile çık)\n"
    "/istatistik - bot kullanım sayıları\n"
    "/yardim - bu mesaj\n"
    "Yönetici: /duyuruekle <metin>, /sinavekle <YYYY-AA-GG> <ders>,\n"
    "/dersekle <gün> <SS:DD> <ders> [derslik], /programsil, /hatatest\n"
    "(Komutları Türkçe harflerle de yazabilirsin: /sınav, /hatırlat ...)"
)

WEATHER_CODES = {
    0: "açık", 1: "az bulutlu", 2: "parçalı bulutlu", 3: "kapalı",
    45: "sisli", 48: "kırağılı sis", 51: "hafif çiseleme", 53: "çiseleme", 55: "yoğun çiseleme",
    61: "hafif yağmur", 63: "yağmurlu", 65: "kuvvetli yağmur", 71: "hafif kar", 73: "karlı",
    75: "yoğun kar", 80: "sağanak", 81: "kuvvetli sağanak", 82: "şiddetli sağanak",
    95: "gök gürültülü fırtına", 96: "dolulu fırtına", 99: "şiddetli dolulu fırtına",
}

ADMIN_ONLY = "Bu komut sadece yöneticiler için."

DAY_NAMES = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
# normalize edilmis ad / kisaltma -> 1..7
_DAY_KEYS = {}
for _i, _n in enumerate(DAY_NAMES, 1):
    _k = _n.translate(str.maketrans("ıİşŞğĞüÜöÖçÇ", "iisSgGuUoOcC")).lower()
    _DAY_KEYS[_k] = _i
    _DAY_KEYS[_k[:3]] = _i
_DAY_KEYS["pzt"] = 1
_DAY_KEYS["prs"] = 4
_DAY_KEYS["cmt"] = 6


def parse_day(word):
    return _DAY_KEYS.get(normalize_command(word))


def parse_hhmm(word):
    try:
        h, m = word.split(":")
        h, m = int(h), int(m)
    except ValueError:
        return None
    return f"{h:02d}:{m:02d}" if 0 <= h < 24 and 0 <= m < 60 else None


def default_fetch_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "bulut-ders-botu"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode())


class Bot:
    def __init__(self, store, admin_ids=(), fetch_json=default_fetch_json, now=None):
        self.store = store
        self.admins = {int(a) for a in admin_ids if str(a).strip()}
        self.fetch_json = fetch_json
        self._now = now or (lambda: datetime.now(timezone.utc))
        self.handlers = {
            "start": self.cmd_help, "yardim": self.cmd_help, "help": self.cmd_help,
            "duyuru": self.cmd_duyuru, "duyuruekle": self.cmd_duyuruekle,
            "sinav": self.cmd_sinav, "sinavekle": self.cmd_sinavekle,
            "hava": self.cmd_hava,
            "not": self.cmd_not, "notlar": self.cmd_notlar,
            "hatirlat": self.cmd_hatirlat,
            "istatistik": self.cmd_istatistik,
            "program": self.cmd_program, "bugun": self.cmd_bugun,
            "dersekle": self.cmd_dersekle, "programsil": self.cmd_programsil,
            "abone": self.cmd_abone, "aboneiptal": self.cmd_aboneiptal,
            "hatatest": self.cmd_hatatest,
        }

    def handle(self, text, user_id, chat_id):
        """Mesajı işler, cevap metnini döndürür."""
        if not text or not text.startswith("/"):
            return "Komutları görmek için /yardim yaz."
        head, _, arg = text.strip().partition(" ")
        cmd = normalize_command(head[1:].split("@")[0])  # /hava@emir_bulut_ders_bot -> hava
        fn = self.handlers.get(cmd)
        if fn is None:
            return f"Bilinmeyen komut: {head}. /yardim yazabilirsin."
        self.store.incr_stat(cmd)
        return fn(arg.strip(), int(user_id), int(chat_id))

    # ---------- komutlar ----------
    def cmd_help(self, arg, uid, cid):
        return HELP

    def cmd_duyuru(self, arg, uid, cid):
        items = self.store.latest_announcements(5)
        if not items:
            return "Henüz duyuru yok."
        lines = []
        for it in items:
            when = it["sk"].split("#")[0][:10]
            lines.append(f"• [{when}] {it['text']}")
        return "Son duyurular:\n" + "\n".join(lines)

    def cmd_duyuruekle(self, arg, uid, cid):
        if uid not in self.admins:
            return ADMIN_ONLY
        if not arg:
            return "Kullanım: /duyuruekle <metin>"
        self.store.add_announcement(arg[:500])
        return "Duyuru eklendi."

    def cmd_sinav(self, arg, uid, cid):
        today = self._now().astimezone(TR).date()
        items = self.store.upcoming_exams(today.isoformat())
        if not items:
            return "Yaklaşan sınav yok."
        lines = []
        for it in items:
            d = date.fromisoformat(it["sk"].split("#")[0])
            left = (d - today).days
            when = "bugün" if left == 0 else f"{left} gün kaldı"
            lines.append(f"• {d.isoformat()} {it['course']} ({when})")
        return "Yaklaşan sınavlar:\n" + "\n".join(lines)

    def cmd_sinavekle(self, arg, uid, cid):
        if uid not in self.admins:
            return ADMIN_ONLY
        d, _, course = arg.partition(" ")
        usage = "Kullanım: /sinavekle 2026-12-25 Bulut Bilişim"
        try:
            date.fromisoformat(d)
        except ValueError:
            return usage
        if not course.strip():
            return "Ders adı eksik. " + usage
        self.store.add_exam(d, course.strip()[:100])
        return f"Sınav eklendi: {d} {course.strip()}"

    def weather_text(self, city):
        q = urllib.parse.quote(city)
        try:
            geo = self.fetch_json(
                f"https://geocoding-api.open-meteo.com/v1/search?name={q}&count=1&language=tr"
            )
            if not geo.get("results"):
                return f"'{city}' bulunamadı."
            p = geo["results"][0]
            w = self.fetch_json(
                "https://api.open-meteo.com/v1/forecast?latitude={}&longitude={}"
                "&current=temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code"
                .format(p["latitude"], p["longitude"])
            )["current"]
        except Exception:
            return "Hava durumu servisine şu an ulaşılamıyor, biraz sonra tekrar dene."
        desc = WEATHER_CODES.get(w.get("weather_code"), "bilinmiyor")
        return (
            f"{p['name']}: {w['temperature_2m']}°C, {desc}\n"
            f"Nem %{w['relative_humidity_2m']}, rüzgâr {w['wind_speed_10m']} km/s"
        )

    def cmd_hava(self, arg, uid, cid):
        return self.weather_text(arg or "Ankara")

    def cmd_not(self, arg, uid, cid):
        if not arg:
            return "Kullanım: /not <metin>"
        self.store.add_note(uid, arg[:500])
        return "Not kaydedildi. /notlar ile görebilirsin."

    def cmd_notlar(self, arg, uid, cid):
        if normalize_command(arg) == "sil":
            n = self.store.clear_notes(uid)
            return f"{n} not silindi."
        items = self.store.list_notes(uid, 10)
        if not items:
            return "Hiç notun yok. /not <metin> ile ekleyebilirsin."
        return "Notların:\n" + "\n".join(f"{i}. {it['text']}" for i, it in enumerate(items, 1))

    def cmd_hatirlat(self, arg, uid, cid):
        mins, _, text = arg.partition(" ")
        if not mins.isdigit() or not text.strip():
            return "Kullanım: /hatirlat 30 Ödevi teslim et"
        m = int(mins)
        if not 1 <= m <= 7 * 24 * 60:
            return "Süre 1 dakika ile 1 hafta arasında olmalı."
        due = self._now() + timedelta(minutes=m)
        self.store.add_reminder(due.strftime("%Y-%m-%dT%H:%M:%S"), cid, text.strip()[:300])
        return f"Tamam, {m} dakika sonra hatırlatacağım ({due.astimezone(TR):%H:%M})."

    def cmd_istatistik(self, arg, uid, cid):
        stats = self.store.stats()
        if not stats:
            return "Henüz istatistik yok."
        total = sum(stats.values())
        lines = [f"/{k}: {v}" for k, v in sorted(stats.items(), key=lambda kv: -kv[1])]
        return f"Toplam {total} komut:\n" + "\n".join(lines)

    # ---------- ders programi ----------
    def _today(self):
        return self._now().astimezone(TR)

    @staticmethod
    def _class_line(it):
        _, hhmm, _ = it["sk"].split("#")
        room = f" ({it['room']})" if it.get("room") else ""
        return f"{hhmm} {it['course']}{room}"

    def cmd_program(self, arg, uid, cid):
        items = self.store.list_classes()
        if not items:
            return "Ders programı boş."
        by_day = {}
        for it in sorted(items, key=lambda i: i["sk"]):
            by_day.setdefault(int(it["sk"].split("#")[0]), []).append(self._class_line(it))
        out = []
        for d in sorted(by_day):
            out.append(f"{DAY_NAMES[d - 1]}:")
            out += [f"  • {line}" for line in by_day[d]]
        return "Haftalık ders programı:\n" + "\n".join(out)

    def todays_classes(self):
        day = self._today().isoweekday()
        items = sorted(self.store.list_classes(day), key=lambda i: i["sk"])
        return day, [self._class_line(it) for it in items]

    def cmd_bugun(self, arg, uid, cid):
        day, lines = self.todays_classes()
        if not lines:
            return f"Bugün ({DAY_NAMES[day - 1]}) ders yok."
        return f"Bugün ({DAY_NAMES[day - 1]}):\n" + "\n".join(f"• {l}" for l in lines)

    def cmd_dersekle(self, arg, uid, cid):
        if uid not in self.admins:
            return ADMIN_ONLY
        usage = "Kullanım: /dersekle Pazartesi 09:00 Bulut Bilişim [D-201]"
        parts = arg.split()
        if len(parts) < 3:
            return usage
        day, hhmm = parse_day(parts[0]), parse_hhmm(parts[1])
        if not day or not hhmm:
            return usage
        rest = parts[2:]
        room = ""
        if len(rest) > 1 and rest[-1].startswith("[") and rest[-1].endswith("]"):
            room = rest.pop()[1:-1]
        course = " ".join(rest)[:100]
        self.store.add_class(day, hhmm, course, room[:30])
        return f"Ders eklendi: {DAY_NAMES[day - 1]} {hhmm} {course}" + (f" ({room})" if room else "")

    def cmd_programsil(self, arg, uid, cid):
        if uid not in self.admins:
            return ADMIN_ONLY
        return f"{self.store.clear_classes()} ders silindi."

    # ---------- sabah ozeti ----------
    def cmd_abone(self, arg, uid, cid):
        city = arg.strip()[:50] or "Ankara"
        self.store.add_subscriber(cid, city)
        return (f"Abone oldun! Her sabah 08:00'de günlük özet göndereceğim (hava: {city}).\n"
                "Çıkmak için /aboneiptal")

    def cmd_aboneiptal(self, arg, uid, cid):
        if self.store.remove_subscriber(cid):
            return "Abonelikten çıktın, artık sabah özeti gelmeyecek."
        return "Zaten abone değilsin."

    def daily_digest(self, city):
        today = self._today()
        parts = [f"☀️ Günaydın! {today:%d.%m.%Y} {DAY_NAMES[today.isoweekday() - 1]}"]
        _, lines = self.todays_classes()
        parts.append("📚 Bugünkü dersler:\n" + ("\n".join(f"• {l}" for l in lines) if lines else "• Ders yok"))
        soon = []
        for it in self.store.upcoming_exams(today.date().isoformat()):
            d = date.fromisoformat(it["sk"].split("#")[0])
            left = (d - today.date()).days
            if left <= 7:
                soon.append(f"• {it['course']} - " + ("BUGÜN" if left == 0 else f"{left} gün"))
        if soon:
            parts.append("📝 Bu hafta sınavlar:\n" + "\n".join(soon))
        ann = self.store.latest_announcements(2)
        if ann:
            parts.append("📢 Son duyurular:\n" + "\n".join(f"• {a['text']}" for a in ann))
        parts.append("🌤 " + self.weather_text(city))
        return "\n\n".join(parts)

    # ---------- izleme demosu ----------
    def cmd_hatatest(self, arg, uid, cid):
        if uid not in self.admins:
            return ADMIN_ONLY
        raise RuntimeError("Kasıtlı test hatası (/hatatest) - alarm demosu")
