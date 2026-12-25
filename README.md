# AutoMax — sotuv bor, foyda qayerda?

Avtosalon tarmog'i tahlili (o'quv loyihasi): 6 filial, 5 brend, 2026-yil 1-yanvar – 30-noyabr.
**Python (tozalash) → SQL Server → Power BI**

Asosiy savol: mashinalar sotilyapti, lekin foyda kam va ombor to'lib boryapti. 2027-yil xarid byudjetini qayerga yo'naltirish kerak?

## Natija
| Ko'rsatkich | Qiymat |
|---|---|
| Daromad | $4 420 960 (245 ta sotuv) |
| Foyda | $343 810 (xarid narxiga nisbatan marja 8,43%) |
| Sotilgunga qadar o'rtacha muddat | 41 kun |
| Ombordagi mashinalar | 55 ta, $1 079 620; 31 tasi 90 kundan ortiq |

## Tuzilma
| Joy | Nima bor |
|---|---|
| `etl/*_dirty.csv`, `*_clean.csv` | Xom va tozalangan data |
| `etl/cleaning_process.ipynb` | pandas bilan tozalash va SQL Server ga yuklash |
| `etl/AutoMaxDB.sql` | Baza, jadvallar, kalitlar, view lar |
| `etl/build_analytics.py` | 4–7-sahifalar uchun statistik jadvallar (`an` sxemasi) |
| `powerbi/AutoMax_Dashboard.pbix` | 7 sahifali dashboard |
| `docs/Python_tozalash.pdf` | Tozalash bosqichlari |

## Ishga tushirish
SQL Server (localhost, Windows auth) va ODBC Driver 17+ kerak.
1. `etl/` papkasida `cleaning_process.ipynb` ni ishga tushiring.
2. `python build_analytics.py`
3. `powerbi/AutoMax_Dashboard.pbix` ni oching va Refresh qiling.
