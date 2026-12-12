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
    "/istatistik - bot kullanım sayıları\n"
    "/yardim - bu mesaj\n"
    "Yönetici: /duyuruekle <metin>, /sinavekle <YYYY-AA-GG> <ders>\n"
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

    def cmd_hava(self, arg, uid, cid):
        city = arg or "Ankara"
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
