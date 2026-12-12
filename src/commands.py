"""Bot komutlari. Saf mantik: depolama (store) ve HTTP (fetch_json) disaridan verilir,
boylece testlerde sahte nesnelerle calistirilabilir."""
import json
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

TR = timezone(timedelta(hours=3))  # Turkiye saati (UTC+3, yaz saati yok)

HELP = (
    "Merhaba! Ben Bulut Ders Botu. Komutlar:\n"
    "/duyuru - son ders duyurulari\n"
    "/sinav - yaklasan sinavlar ve kalan gun\n"
    "/hava <sehir> - anlik hava durumu (or. /hava Ankara)\n"
    "/not <metin> - kisisel not ekle\n"
    "/notlar - notlarini listele (/notlar sil ile temizle)\n"
    "/hatirlat <dakika> <metin> - hatirlatici kur\n"
    "/istatistik - bot kullanim sayilari\n"
    "/yardim - bu mesaj\n"
    "Yonetici: /duyuruekle <metin>, /sinavekle <YYYY-AA-GG> <ders>"
)

WEATHER_CODES = {
    0: "acik", 1: "az bulutlu", 2: "parcali bulutlu", 3: "kapali",
    45: "sisli", 48: "kiragili sis", 51: "hafif ciseleme", 53: "ciseleme", 55: "yogun ciseleme",
    61: "hafif yagmur", 63: "yagmurlu", 65: "kuvvetli yagmur", 71: "hafif kar", 73: "karli",
    75: "yogun kar", 80: "saganak", 81: "kuvvetli saganak", 82: "siddetli saganak",
    95: "gok gurultulu firtina", 96: "dolulu firtina", 99: "siddetli dolulu firtina",
}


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
        """Mesaji isler, cevap metnini dondurur (komut degilse None)."""
        if not text or not text.startswith("/"):
            return "Komutlari gormek icin /yardim yaz."
        head, _, arg = text.strip().partition(" ")
        cmd = head[1:].split("@")[0].lower()  # /hava@emir_bulut_ders_bot -> hava
        fn = self.handlers.get(cmd)
        if fn is None:
            return f"Bilinmeyen komut: /{cmd}. /yardim yazabilirsin."
        self.store.incr_stat(cmd)
        return fn(arg.strip(), int(user_id), int(chat_id))

    # ---------- komutlar ----------
    def cmd_help(self, arg, uid, cid):
        return HELP

    def cmd_duyuru(self, arg, uid, cid):
        items = self.store.latest_announcements(5)
        if not items:
            return "Henuz duyuru yok."
        lines = []
        for it in items:
            when = it["sk"].split("#")[0][:10]
            lines.append(f"- [{when}] {it['text']}")
        return "Son duyurular:\n" + "\n".join(lines)

    def cmd_duyuruekle(self, arg, uid, cid):
        if uid not in self.admins:
            return "Bu komut sadece yoneticiler icin."
        if not arg:
            return "Kullanim: /duyuruekle <metin>"
        self.store.add_announcement(arg[:500])
        return "Duyuru eklendi."

    def cmd_sinav(self, arg, uid, cid):
        today = self._now().astimezone(TR).date()
        items = self.store.upcoming_exams(today.isoformat())
        if not items:
            return "Yaklasan sinav yok."
        lines = []
        for it in items:
            d = date.fromisoformat(it["sk"].split("#")[0])
            left = (d - today).days
            when = "bugun" if left == 0 else f"{left} gun kaldi"
            lines.append(f"- {d.isoformat()} {it['course']} ({when})")
        return "Yaklasan sinavlar:\n" + "\n".join(lines)

    def cmd_sinavekle(self, arg, uid, cid):
        if uid not in self.admins:
            return "Bu komut sadece yoneticiler icin."
        d, _, course = arg.partition(" ")
        try:
            date.fromisoformat(d)
        except ValueError:
            return "Kullanim: /sinavekle 2026-12-25 Bulut Bilisim"
        if not course.strip():
            return "Ders adi eksik. Kullanim: /sinavekle 2026-12-25 Bulut Bilisim"
        self.store.add_exam(d, course.strip()[:100])
        return f"Sinav eklendi: {d} {course.strip()}"

    def cmd_hava(self, arg, uid, cid):
        city = arg or "Ankara"
        q = urllib.parse.quote(city)
        try:
            geo = self.fetch_json(
                f"https://geocoding-api.open-meteo.com/v1/search?name={q}&count=1&language=tr"
            )
            if not geo.get("results"):
                return f"'{city}' bulunamadi."
            p = geo["results"][0]
            w = self.fetch_json(
                "https://api.open-meteo.com/v1/forecast?latitude={}&longitude={}"
                "&current=temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code"
                .format(p["latitude"], p["longitude"])
            )["current"]
        except Exception:
            return "Hava durumu servisine su an ulasilamiyor, biraz sonra tekrar dene."
        desc = WEATHER_CODES.get(w.get("weather_code"), "bilinmiyor")
        return (
            f"{p['name']}: {w['temperature_2m']}°C, {desc}\n"
            f"Nem %{w['relative_humidity_2m']}, ruzgar {w['wind_speed_10m']} km/s"
        )

    def cmd_not(self, arg, uid, cid):
        if not arg:
            return "Kullanim: /not <metin>"
        self.store.add_note(uid, arg[:500])
        return "Not kaydedildi. /notlar ile gorebilirsin."

    def cmd_notlar(self, arg, uid, cid):
        if arg.lower() == "sil":
            n = self.store.clear_notes(uid)
            return f"{n} not silindi."
        items = self.store.list_notes(uid, 10)
        if not items:
            return "Hic notun yok. /not <metin> ile ekleyebilirsin."
        return "Notlarin:\n" + "\n".join(f"{i}. {it['text']}" for i, it in enumerate(items, 1))

    def cmd_hatirlat(self, arg, uid, cid):
        mins, _, text = arg.partition(" ")
        if not mins.isdigit() or not text.strip():
            return "Kullanim: /hatirlat 30 Odevi teslim et"
        m = int(mins)
        if not 1 <= m <= 7 * 24 * 60:
            return "Sure 1 dakika ile 1 hafta arasinda olmali."
        due = self._now() + timedelta(minutes=m)
        self.store.add_reminder(due.strftime("%Y-%m-%dT%H:%M:%S"), cid, text.strip()[:300])
        return f"Tamam, {m} dakika sonra hatirlatacagim ({due.astimezone(TR):%H:%M})."

    def cmd_istatistik(self, arg, uid, cid):
        stats = self.store.stats()
        if not stats:
            return "Henuz istatistik yok."
        total = sum(stats.values())
        lines = [f"/{k}: {v}" for k, v in sorted(stats.items(), key=lambda kv: -kv[1])]
        return f"Toplam {total} komut:\n" + "\n".join(lines)
