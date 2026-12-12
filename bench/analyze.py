"""bench/results.csv -> grafikler (cold_start.png, warm.png) ve summary.md (tablo + maliyet).

Fiyat varsayimlari (AWS Lambda, arm64, Avrupa bolgeleri, 2026 liste fiyati yaklasik):
  hesaplama: 0.0000133334 USD / GB-saniye, istek: 0.20 USD / 1 milyon
Karsilastirma: 7/24 acik en kucuk sanal makine (EC2 t4g.nano) ~ 3.07 USD/ay (0.0042 USD/saat).
Ucretsiz katman (ayda 1M istek + 400.000 GB-s) hesaba KATILMAMISTIR.
"""
import csv
import statistics as st
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).parent
GB_S = 0.0000133334
PER_REQ = 0.20 / 1_000_000
VM_MONTH = 0.0042 * 730

rows = list(csv.DictReader(open(HERE / "results.csv", encoding="utf-8-sig")))
mems = sorted({int(r["memory_mb"]) for r in rows})


def vals(mem, kind, col):
    # Turkce Windows'ta CSV ondalik ayiraci virgul olabilir
    return [float(r[col].replace(",", ".")) for r in rows if int(r["memory_mb"]) == mem and r["kind"] == kind]


summary = []
for m in mems:
    cold = vals(m, "cold", "total_ms")
    warm = vals(m, "warm", "lambda_duration_ms")
    billed = st.mean(vals(m, "warm", "billed_ms"))
    cost_1m = 1_000_000 * (billed / 1000) * (m / 1024) * GB_S + 1_000_000 * PER_REQ
    summary.append({
        "mem": m, "cold_mean": st.mean(cold), "cold_sd": st.pstdev(cold),
        "warm_mean": st.mean(warm), "warm_p95": sorted(warm)[int(0.95 * (len(warm) - 1))],
        "billed": billed, "cost_1m": cost_1m,
    })

# --- Grafik 1: cold start ---
fig, ax = plt.subplots(figsize=(7, 4))
x = [str(s["mem"]) for s in summary]
ax.bar(x, [s["cold_mean"] for s in summary], yerr=[s["cold_sd"] for s in summary],
       color="#4C78A8", capsize=4)
for i, s in enumerate(summary):
    ax.text(i, s["cold_mean"] + s["cold_sd"] + 120, f"{s['cold_mean']:.0f} ms", ha="center", fontsize=9)
ax.set_xlabel("Lambda bellek (MB)")
ax.set_ylabel("Soğuk başlatma süresi (ms)")
ax.set_title("Bellek boyutuna göre cold start (5 tur ortalaması)")
ax.spines[["top", "right"]].set_visible(False)
fig.tight_layout()
fig.savefig(HERE / "cold_start.png", dpi=150)

# --- Grafik 2: cold vs warm ---
fig, ax = plt.subplots(figsize=(7, 4))
ax.plot(x, [s["cold_mean"] for s in summary], "o-", label="Soğuk (ilk istek)", color="#4C78A8")
ax.plot(x, [s["warm_mean"] for s in summary], "o-", label="Sıcak (sonraki istekler)", color="#F58518")
ax.set_yscale("log")
ax.set_xlabel("Lambda bellek (MB)")
ax.set_ylabel("Süre (ms, log ölçek)")
ax.set_title("Soğuk ve sıcak çağrı süreleri")
ax.legend(frameon=False)
ax.spines[["top", "right"]].set_visible(False)
fig.tight_layout()
fig.savefig(HERE / "warm.png", dpi=150)

# --- Ozet tablo ---
lines = [
    "| Bellek | Cold start ort. (±sd) | Sıcak ort. | Sıcak p95 | Faturalanan (sıcak) | 1M istek maliyeti |",
    "|---|---|---|---|---|---|",
]
for s in summary:
    lines.append(
        f"| {s['mem']} MB | {s['cold_mean']:.0f} ms (±{s['cold_sd']:.0f}) | {s['warm_mean']:.0f} ms | "
        f"{s['warm_p95']:.0f} ms | {s['billed']:.0f} ms | ${s['cost_1m']:.2f} |"
    )
lines += ["", f"Karşılaştırma: 7/24 açık EC2 t4g.nano ≈ ${VM_MONTH:.2f}/ay (istek olsun olmasın)."]
(HERE / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
print("\n".join(lines))
