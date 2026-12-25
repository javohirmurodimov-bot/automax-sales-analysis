"""AutoMax — 4–7-sahifalar uchun statistik jadvallar (Python -> SQL Server, sxema `an`).

Manba: AutoMaxDB (dbo.cars, dbo.sales, dbo.branches — AutoMaxDB.sql + cleaning_process.ipynb yuklagan).
Natija: AutoMaxDB.an.* jadvallari. Power BI ularni o'qiydi (sale_detail va unsold_detail
Power Query ichida vw_sales_full / vw_unsold_cars ga qo'shiladi).

AutoMaxDB.sql faqat dbo obyektlarini o'chiradi, shuning uchun `an` jadvallari saqlanib qoladi;
lekin dbo ma'lumoti qayta yuklansa, bu skriptni ham qayta ishga tushiring.

Ishga tushirish:  python build_analytics.py
"""
import json
import os
import re
import sys
import warnings

import numpy as np
import pandas as pd
import pyodbc
from scipy import stats
from sqlalchemy import NVARCHAR, create_engine, text

warnings.filterwarnings("ignore")
sys.stdout.reconfigure(encoding="utf-8")

SERVER, DATABASE, SCHEMA = "localhost", "AutoMaxDB", "an"
ANALYSIS_DATE = pd.Timestamp("2026-12-01")
OLD_DAYS = 60          # 60 kun qoidasi
MARGIN_CUT = 7.0       # yuqori / past marja chegarasi, %
SUPPLY_CUT = 90        # zaxira chegarasi, kun
MIN_EVIDENCE = 3       # ko'chirish: o'sha filialda shu modeldan kamida 3 ta savdo
BIG_MODEL = 10         # issiqlik xaritasi: 10+ savdoli modellar
HERE = os.path.dirname(os.path.abspath(__file__))

DRIVER = sorted(d for d in pyodbc.drivers() if re.fullmatch(r"ODBC Driver \d+ for SQL Server", d))[-1]
ENGINE = create_engine(
    f"mssql+pyodbc://@{SERVER}/{DATABASE}?driver={DRIVER.replace(' ', '+')}&trusted_connection=yes",
    fast_executemany=True)

# ------------------------------------------------------------------ load
with ENGINE.connect() as cn:
    c = pd.read_sql("SELECT * FROM dbo.cars", cn, parse_dates=["purchase_date"])
    s = pd.read_sql("SELECT * FROM dbo.sales", cn, parse_dates=["sale_date"])
    b = pd.read_sql("SELECT * FROM dbo.branches", cn)
for df, cols in ((c, ["purchase_price_usd"]), (s, ["sale_price_usd"])):
    for col in cols:
        df[col] = df[col].astype(float)

c = c.merge(b[["branch_id", "branch_name"]], on="branch_id")
c["fil"] = c.branch_name.str.replace(" filiali", "", regex=False)
c["sold"] = c.car_id.isin(s.car_id)
d = s.merge(c, on="car_id")
d["profit"] = d.sale_price_usd - d.purchase_price_usd
d["m"] = d.profit / d.purchase_price_usd * 100
d["days"] = (d.sale_date - d.purchase_date).dt.days
u = c[~c.sold].copy()
u["age"] = (ANALYSIS_DATE - u.purchase_date).dt.days
SEG_B = [0, 12000, 20000, 30000, 1e9]
SEG_L = ["Arzon (<12K)", "O'rta (12–20K)", "Yuqori (20–30K)", "Premium (>30K)"]
for df in (c, d, u):
    df["seg"] = pd.cut(df.purchase_price_usd, SEG_B, labels=SEG_L).astype(str)
assert len(d) == 245 and len(u) == 55, (len(d), len(u))

T = {}      # name -> DataFrame written to an.<name>
KPI = []    # (key, value, text)


def kpi(key, value=None, txt=None):
    KPI.append({"key": key, "value": None if value is None else float(value), "text": txt})


def pct_lab(x):
    return f"{x:+.1f}%".replace("-", "−")


# ------------------------------------------------------------------ P4: per-sale details
d["price_vs_model"] = d.sale_price_usd / d.groupby("model").sale_price_usd.transform("median") - 1
d["purchase_vs_model"] = d.purchase_price_usd / d.groupby("model").purchase_price_usd.transform("median") - 1
BANDS = [(-1e9, 0, "Zarar (<0%)"), (0, 3, "0–3%"), (3, 6, "3–6%"), (6, 9, "6–9%"), (9, 12, "9–12%"),
         (12, 1e9, "12% va undan yuqori")]


def band(m):
    for i, (lo, hi, lab) in enumerate(BANDS):
        if lo <= m < hi or (i == 0 and m < 0):
            return i + 1, lab
    raise ValueError(m)


d["band_order"], d["margin_band"] = zip(*d.m.map(band))
EDGES = list(range(-9, 28, 3))
mc = d.m.clip(-8.99, 26.99)
d["hist_order"] = np.digitize(mc, EDGES)  # 1..12
d["hist_bin"] = d.hist_order.map(lambda i: f"{EDGES[i - 1]}…{EDGES[i]}%".replace("-", "−"))
d["seg_order"] = d.seg.map({k: i + 1 for i, k in enumerate(SEG_L)})

# model order for the heatmap: overall median days to sell (fastest first)
heat_order = d.groupby("model").days.median().sort_values().rank(method="first").astype(int)
d["model_heat_order"] = d.model.map(heat_order)
T["sale_detail"] = d[["sale_id", "margin_band", "band_order", "hist_bin", "hist_order", "price_vs_model",
                      "purchase_vs_model", "seg", "seg_order", "model_heat_order"]].copy()

kpi("p4_low_share", (d.m < 3).mean())
kpi("p4_low_n", (d.m < 3).sum())
kpi("p4_loss_n", (d.profit < 0).sum())
kpi("p4_loss_disc", d[d.profit < 0].price_vs_model.median())
kpi("p4_median_margin", d.m.median() / 100)

# box plot (model) — Tukey whiskers 1.5 IQR
box = []
for mdl, x in d.groupby("model"):
    v = x.m.values
    q1, med, q3 = np.percentile(v, [25, 50, 75])
    iqr = q3 - q1
    lo, hi = v[v >= q1 - 1.5 * iqr].min(), v[v <= q3 + 1.5 * iqr].max()
    box.append({"model": mdl, "brand": x.brand.iloc[0], "n": len(v), "q1": q1 / 100, "med": med / 100,
                "q3": q3 / 100, "lo": lo / 100, "hi": hi / 100,
                "outliers": int(((v < lo) | (v > hi)).sum()), "loss_n": int((x.profit < 0).sum())})
box = pd.DataFrame(box).sort_values(["med", "model"]).reset_index(drop=True)
box["ord"] = box.index + 1
box["label"] = box.model + " (" + box.n.astype(str) + ")"
T["box"] = box


# variance explained: model R² + extra R² of other factors on top of model, Kruskal-Wallis p
def r2(cols):
    X = pd.get_dummies(d[cols].astype(str), drop_first=True).astype(float)
    X.insert(0, "c", 1.0)
    beta = np.linalg.lstsq(X.values, d.m.values, rcond=None)[0]
    res = d.m.values - X.values @ beta
    return 1 - res @ res / ((d.m - d.m.mean()) ** 2).sum()


def kw(k):
    return float(stats.kruskal(*[x.m.values for _, x in d.groupby(k)]).pvalue)


base = r2(["model"])
var = [("Model", base, kw("model")),
       ("Filial", r2(["model", "branch_name"]) - base, kw("branch_name")),
       ("Menejer", r2(["model", "manager"]) - base, kw("manager")),
       ("To'lov turi", r2(["model", "payment_type"]) - base, kw("payment_type"))]
rows = []
for i, (f, v, p) in enumerate(var):
    ptxt = "p < 0.001" if p < 0.001 else f"p = {p:.2f}"
    rows.append({"factor": f, "ord": i + 1, "r2": v, "p": p, "significant": int(p < 0.05),
                 "label": f"{f} · {ptxt}" + (" · ahamiyatli" if p < 0.05 else " · ahamiyatsiz")})
T["var"] = pd.DataFrame(rows)
kpi("p4_r2_model", base)
kpi("p4_r2_other3", r2(["model", "branch_name", "manager", "payment_type"]) - base)

# ------------------------------------------------------------------ P5: time = money
c2 = c.merge(s[["car_id", "sale_date"]], on="car_id", how="left")
c2["t"] = np.where(c2.sold, (c2.sale_date - c2.purchase_date).dt.days, (ANALYSIS_DATE - c2.purchase_date).dt.days)


def km(df):
    S, pts = 1.0, [(0, 0.0)]
    for day in sorted(df[df.sold].t.unique()):
        at = (df.t >= day).sum()
        ev = ((df.t == day) & df.sold).sum()
        S *= 1 - ev / at
        pts.append((int(day), 1 - S))
    return pts


kmrows = []
for i, (name, sub) in enumerate([("Umumiy", c2)] + [(sg, c2[c2.seg == sg]) for sg in SEG_L]):
    steps = dict(km(sub))
    cur = 0.0
    for t in range(0, 331):  # har kun uchun qiymat: tooltip istalgan kunda hamma segmentni ko'rsatadi
        cur = steps.get(t, cur)
        kmrows.append({"seg": name, "seg_order": i + 1, "day": t, "sold_share": cur})
T["km"] = pd.DataFrame(kmrows)


def km_at(name, N):
    x = T["km"][(T["km"].seg == name) & (T["km"].day <= N)]
    return x.sold_share.max()


for N in (30, 60, 90):
    kpi(f"p5_km{N}", km_at("Umumiy", N))

cond = []
for i, (lo, lab) in enumerate([(0, "0–30"), (30, "30–60"), (60, "60–90"), (90, "90–120"), (120, "120+")]):
    if lab == "120+":
        alive = c2[(c2.t >= 120) & ((ANALYSIS_DATE - c2.purchase_date).dt.days >= 150)]
        win = 30
    else:
        alive = c2[(c2.t >= lo) & ((ANALYSIS_DATE - c2.purchase_date).dt.days >= lo + 30)]
        win = 30
    cond.append({"lab": lab, "ord": i + 1, "n": len(alive),
                 "p": float((alive.sold & (alive.t < lo + win)).mean())})
T["cond"] = pd.DataFrame(cond)
kpi("p5_cond_new", cond[0]["p"])
kpi("p5_cond_60", cond[2]["p"])

AGE = [(0, 30, "0–30"), (30, 60, "30–60"), (60, 90, "60–90"), (90, 180, "90–180"), (180, 9999, "180+")]


def age_b(a):
    for i, (lo, hi, lab) in enumerate(AGE):
        if lo < a <= hi or (i == 0 and a == 0):
            return i + 1, lab
    raise ValueError(a)


u["age_order"], u["age_bucket"] = zip(*u.age.map(age_b))

# ------------------------------------------------------------------ model table (P6 / P7)
rec = d[d.sale_date >= "2026-06-01"]      # iyun–noyabr: so'nggi 6 oy sotuv sur'ati
mt = pd.DataFrame({
    "brand": c.groupby("model").brand.first(),
    "bought": c.groupby("model").size(),
    "sold": d.groupby("model").size(),
    "rate_month": rec.groupby("model").size() / 6,
    "stock": u.groupby("model").size(),
    "stock_usd": u.groupby("model").purchase_price_usd.sum(),
    "margin": d.groupby("model").profit.sum() / d.groupby("model").purchase_price_usd.sum(),
    "days_avg": d.groupby("model").days.mean(),
})
mt[["sold", "rate_month", "stock", "stock_usd"]] = mt[["sold", "rate_month", "stock", "stock_usd"]].fillna(0)
mt["sell_through"] = mt.sold / mt.bought
mt["supply_days"] = mt.stock / mt.rate_month * 30
mt["gmroi"] = mt.margin * 365 / mt.days_avg
GMED = float(mt.gmroi.median())
G7 = {"A": ("Ko'paytirish", "#3DDC97", 1), "B": ("Avval zaxirani sotish", "#FACC15", 2),
      "C": ("Narx nazorati", "#56B4E9", 3), "D": ("Kamaytirish", "#F2994A", 4)}


def g7(r):
    if r.supply_days <= SUPPLY_CUT:
        return "A" if r.gmroi >= GMED else "C"
    return "B" if r.gmroi >= GMED else "D"


mt["grp"] = mt.apply(g7, axis=1)
mt["grp_name"] = mt.grp.map(lambda g: G7[g][0])
mt["grp_color"] = mt.grp.map(lambda g: G7[g][1])
mt["grp_order"] = mt.grp.map(lambda g: G7[g][2])
mt = mt.sort_values("gmroi", ascending=False)
mt["gmroi_rank"] = range(1, len(mt) + 1)
mt.index.name = "model"
mo = mt.reset_index()
mo.loc[mo.stock == 0, ["supply_days", "stock_usd"]] = np.nan   # zaxira yo'q -> bo'sh
mo["supply_plot"] = mo.supply_days.fillna(0)                   # scatter uchun: zaxira 0 kun
T["model"] = mo
kpi("p7_gmroi_median", GMED)
up = list(mt[mt.grp == "A"].index)
over = list(mt[mt.grp.isin(["B", "D"])].index)
kpi("p7_up_n", len(up), ", ".join(up))
kpi("p7_over_usd", mt[mt.grp.isin(["B", "D"])].stock_usd.sum(), ", ".join(over))

# ------------------------------------------------------------------ P6: unsold action matrix
G6 = {"A": ("Eski + past marja", "Ko'chirish yoki ulgurji sotish", "#F2994A", 1),
      "B": ("Eski + yuqori marja", "Chegirma bilan tez sotish", "#FACC15", 2),
      "C": ("Yangi + past marja", "Chegirmasiz sotish, 60-kunni kuzatish", "#56B4E9", 3),
      "D": ("Yangi + yuqori marja", "Kutish mumkin", "#3DDC97", 4)}
u = u.merge(mt[["margin"]].rename(columns={"margin": "model_margin"}), left_on="model", right_index=True)


def g6(r):
    if r.age > OLD_DAYS:
        return "A" if r.model_margin * 100 < MARGIN_CUT else "B"
    return "C" if r.model_margin * 100 < MARGIN_CUT else "D"


u["grp"] = u.apply(g6, axis=1)
T["unsold_detail"] = u[["car_id", "age_bucket", "age_order", "model_margin", "grp"]].copy()
T["grp6"] = pd.DataFrame([{"grp": k, "grp_name": v[0], "action": v[1], "color": v[2], "ord": v[3]}
                          for k, v in G6.items()])

md = d.groupby(["model", "fil"]).agg(n=("days", "size"), days=("days", "median")).reset_index()
tr = []
for r in u[u.age > OLD_DAYS].itertuples():
    o = md[(md.model == r.model) & (md.fil != r.fil) & (md.n >= MIN_EVIDENCE)].sort_values(["days", "fil"])
    if len(o):
        tr.append({"car_id": r.car_id, "model": r.model, "brand": r.brand, "branch_id": r.branch_id,
                   "from_branch": r.fil, "age": int(r.age), "to_branch": o.iloc[0].fil,
                   "to_days": float(o.iloc[0].days), "to_n": int(o.iloc[0].n), "usd": float(r.purchase_price_usd)})
T["transfer"] = pd.DataFrame(tr).sort_values("age", ascending=False)

# ------------------------------------------------------------------ P7: flow + segments
months = pd.period_range("2026-01", "2026-11", freq="M")
fl = pd.DataFrame({"kirim": c.groupby(c.purchase_date.dt.to_period("M")).size(),
                   "sotuv": s.groupby(s.sale_date.dt.to_period("M")).size()}).reindex(months).fillna(0)
fl["ombor"] = (fl.kirim - fl.sotuv).cumsum()
MN = ["Yan", "Fev", "Mar", "Apr", "May", "Iyn", "Iyl", "Avg", "Sen", "Okt", "Noy"]
T["flow"] = pd.DataFrame([{"month": p.to_timestamp(), "label": MN[i], "ord": i + 1, "kirim": int(r.kirim),
                           "sotuv": int(r.sotuv), "ombor": int(r.ombor)} for i, (p, r) in enumerate(fl.iterrows())])
peak = T["flow"].loc[T["flow"].ombor.idxmax()]
kpi("p7_stock_growth", None, f"{int(T['flow'].ombor.iloc[0])} → {int(peak.ombor)}")
kpi("p7_buy_gt_sell", int((fl.kirim > fl.sotuv).sum()))
seg = []
for i, sg in enumerate(SEG_L):
    x = d[d.seg == sg]
    mg = x.profit.sum() / x.purchase_price_usd.sum()
    tn = 365 / x.days.mean()
    seg.append({"seg": sg, "ord": i + 1, "margin": mg, "turns": tn, "gmroi": mg * tn, "n": len(x),
                "label": f"marja {mg * 100:.1f}% × {tn:.1f} aylanish"})
T["segment"] = pd.DataFrame(seg)

T["kpi"] = pd.DataFrame(KPI)

# ------------------------------------------------------------------ write
with ENGINE.begin() as cn:
    cn.execute(text(f"IF SCHEMA_ID('{SCHEMA}') IS NULL EXEC('CREATE SCHEMA {SCHEMA}')"))
for name, df in T.items():
    # matn ustunlari NVARCHAR: "→", "−", "…" belgilari VARCHAR da "?" ga aylanadi
    nv = {c_: NVARCHAR(200) for c_ in df.columns if pd.api.types.is_string_dtype(df[c_]) or df[c_].dtype == object}
    df.to_sql(name, ENGINE, schema=SCHEMA, if_exists="replace", index=False, dtype=nv)
    print(f"{SCHEMA}.{name:<14} {len(df):>4} qator")

summary = {k["key"]: (k["value"] if k["text"] is None else k["text"]) for k in KPI}
summary.update({
    "p6_groups": {g: {"n": int((u.grp == g).sum()), "usd": float(u[u.grp == g].purchase_price_usd.sum())} for g in G6},
    "p6_transfer_n": len(tr), "p6_transfer_usd": float(sum(x["usd"] for x in tr)),
    "p5_old_n": int((u.age > OLD_DAYS).sum()), "p5_old_usd": float(u[u.age > OLD_DAYS].purchase_price_usd.sum()),
    "p7_up": up, "p7_over": over,
    "p7_seg_gmroi": {x["seg"]: x["gmroi"] for x in seg},
})
with open(os.path.join(HERE, "summary.json"), "w", encoding="utf-8") as f:
    json.dump(summary, f, ensure_ascii=False, indent=1, default=float)
print(json.dumps(summary, ensure_ascii=False, default=float))
