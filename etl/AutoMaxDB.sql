/* =====================================================================
   AutoMax — 5.2. SQL Server ga yuklash

   Skript nima qiladi:
     1. AutoMaxDB bazasini yaratadi
     2. dbo.branches, dbo.cars, dbo.sales jadvallarini yaratadi
        (ma'lumot turlari, Primary Key, Foreign Key)
     3. 2 ta VIEW yaratadi: vw_sales_full, vw_unsold_cars

   Ma'lumot bu skript bilan emas, Python orqali yuklanadi:
   cleaning_process.ipynb, 14-bo'lim (pandas.to_sql +
   sqlalchemy/pyodbc). Notebook shu skriptni o'zi ishga tushiradi.

   Skriptni qayta ishga tushirsa bo'ladi: eski view va jadvallar
   avval o'chiriladi, keyin qaytadan yaratiladi (ma'lumot ham o'chadi,
   shuning uchun keyin cleaning_process.ipynb ni qayta ishga tushiring).
   ===================================================================== */


/* ---------------------------------------------------------------------
   1. Baza
   --------------------------------------------------------------------- */
IF DB_ID(N'AutoMaxDB') IS NULL
    CREATE DATABASE AutoMaxDB;
GO

USE AutoMaxDB;
GO


/* ---------------------------------------------------------------------
   Qayta ishga tushirish uchun: eski obyektlarni o'chirish.
   Tartib muhim: avval view lar, keyin FK orqali bog'langan jadvallar
   (sales -> cars -> branches).
   --------------------------------------------------------------------- */
DROP VIEW  IF EXISTS dbo.vw_unsold_cars;
DROP VIEW  IF EXISTS dbo.vw_sales_full;
DROP TABLE IF EXISTS dbo.sales;
DROP TABLE IF EXISTS dbo.cars;
DROP TABLE IF EXISTS dbo.branches;
GO


/* ---------------------------------------------------------------------
   2. Jadvallar
   Turlar:
     - ID va matnlar      -> VARCHAR (uzunligi ma'lumotdagi eng uzun qiymatdan kattaroq)
     - sanalar            -> DATE (vaqt qismi kerak emas)
     - narxlar (USD)      -> DECIMAL(12,2) (pul uchun aniq tur; FLOAT yaxlitlash xatosi beradi)
     - yil, yosh          -> SMALLINT / TINYINT (butun son)
   NULL faqat tozalashda "qoldirish" qarori qabul qilingan ustunlarda:
     cars.year (3 ta) va sales.customer_age (12 ta).
   --------------------------------------------------------------------- */

-- 2.1 Filiallar
CREATE TABLE dbo.branches (
    branch_id    VARCHAR(5)   NOT NULL,
    branch_name  VARCHAR(50)  NOT NULL,
    city         VARCHAR(30)  NOT NULL,
    opened_year  SMALLINT     NOT NULL,

    CONSTRAINT PK_branches PRIMARY KEY (branch_id)
);
GO

-- 2.2 Xarid qilingan mashinalar (omborga kirgan har bir mashina)
CREATE TABLE dbo.cars (
    car_id              VARCHAR(10)    NOT NULL,
    brand               VARCHAR(20)    NOT NULL,
    model               VARCHAR(30)    NOT NULL,
    [year]              SMALLINT       NULL,      -- 3 ta noma'lum yil (0, 2206, bo'sh)
    fuel_type           VARCHAR(10)    NOT NULL,
    purchase_date       DATE           NOT NULL,
    purchase_price_usd  DECIMAL(12,2)  NOT NULL,
    branch_id           VARCHAR(5)     NOT NULL,

    CONSTRAINT PK_cars PRIMARY KEY (car_id),
    CONSTRAINT FK_cars_branches FOREIGN KEY (branch_id)
        REFERENCES dbo.branches (branch_id)
);
GO

-- 2.3 Sotuvlar
CREATE TABLE dbo.sales (
    sale_id         VARCHAR(10)    NOT NULL,
    car_id          VARCHAR(10)    NOT NULL,
    sale_date       DATE           NOT NULL,
    sale_price_usd  DECIMAL(12,2)  NOT NULL,
    payment_type    VARCHAR(10)    NOT NULL,
    customer_age    TINYINT        NULL,          -- 12 ta noma'lum yosh (0, 999, bo'sh)
    manager         VARCHAR(50)    NOT NULL,

    CONSTRAINT PK_sales PRIMARY KEY (sale_id),
    CONSTRAINT FK_sales_cars FOREIGN KEY (car_id)
        REFERENCES dbo.cars (car_id)
);
GO


/* ---------------------------------------------------------------------
   3. View lar (formulalar TZ 6-bo'limidan)
     Foyda               = sotuv narxi - xarid narxi
     Marja (%)           = Foyda / xarid narxi * 100
     Sotilish muddati    = sotuv sanasi - xarid sanasi (kun)
     Omborda turish      = 2026-12-01 - xarid sanasi (kun, faqat sotilmaganlar)
     "Qotib qolgan"      = omborda 90 kundan ortiq turgan
   --------------------------------------------------------------------- */

-- 3.1 vw_sales_full: 3 jadval birlashgan, har bir sotuv foydasi bilan
CREATE VIEW dbo.vw_sales_full
AS
SELECT
    s.sale_id,
    s.sale_date,
    DATEFROMPARTS(YEAR(s.sale_date), MONTH(s.sale_date), 1)          AS sale_month,   -- oy slicer i uchun
    s.sale_price_usd,
    s.payment_type,
    s.customer_age,
    s.manager,
    c.car_id,
    c.brand,
    c.model,
    c.[year],
    c.fuel_type,
    c.purchase_date,
    c.purchase_price_usd,
    b.branch_id,
    b.branch_name,
    b.city,
    s.sale_price_usd - c.purchase_price_usd                            AS profit_usd,
    CAST((s.sale_price_usd - c.purchase_price_usd) * 100.0
         / c.purchase_price_usd AS DECIMAL(6,2))                       AS margin_pct,
    DATEDIFF(DAY, c.purchase_date, s.sale_date)                        AS days_to_sell
FROM dbo.sales    AS s
JOIN dbo.cars     AS c ON c.car_id    = s.car_id
JOIN dbo.branches AS b ON b.branch_id = c.branch_id;
GO

-- 3.2 vw_unsold_cars: sotilmagan (ombordagi) mashinalar va omborda turgan kunlari
CREATE VIEW dbo.vw_unsold_cars
AS
SELECT
    c.car_id,
    c.brand,
    c.model,
    c.[year],
    c.fuel_type,
    c.purchase_date,
    c.purchase_price_usd,
    b.branch_id,
    b.branch_name,
    b.city,
    DATEDIFF(DAY, c.purchase_date, CAST('2026-12-01' AS DATE))         AS days_in_stock,  -- tahlil sanasi
    CASE WHEN DATEDIFF(DAY, c.purchase_date, CAST('2026-12-01' AS DATE)) > 90
         THEN 1 ELSE 0 END                                             AS is_stale        -- 1 = 90 kundan ortiq
FROM dbo.cars     AS c
JOIN dbo.branches AS b ON b.branch_id = c.branch_id
WHERE NOT EXISTS (SELECT 1 FROM dbo.sales AS s WHERE s.car_id = c.car_id);
GO


/* ---------------------------------------------------------------------
   4. Tekshiruv so'rovlari — ma'lumot yuklangandan KEYIN ishga tushiring
   (cleaning_process.ipynb 14.4 da shularni o'zi ham tekshiradi).
   Kutiladigan natija (5.1 tozalash natijasi bilan bir xil):
     branches 6, cars 300, sales 245, sotilmagan 55
     daromad 4 420 960, foyda 343 810, marja 8.43 %, ombor 1 079 620 USD
   --------------------------------------------------------------------- */
/*
SELECT 'branches' AS jadval, COUNT(*) AS qatorlar FROM dbo.branches
UNION ALL SELECT 'cars',  COUNT(*) FROM dbo.cars
UNION ALL SELECT 'sales', COUNT(*) FROM dbo.sales
UNION ALL SELECT 'vw_sales_full',  COUNT(*) FROM dbo.vw_sales_full
UNION ALL SELECT 'vw_unsold_cars', COUNT(*) FROM dbo.vw_unsold_cars;

SELECT SUM(sale_price_usd)                                   AS daromad,
       SUM(profit_usd)                                       AS foyda,
       CAST(SUM(profit_usd) * 100.0 / SUM(purchase_price_usd) AS DECIMAL(6,2)) AS marja_pct
FROM dbo.vw_sales_full;

SELECT COUNT(*) AS sotilmagan, SUM(purchase_price_usd) AS ombordagi_pul, SUM(is_stale) AS qotib_qolgan
FROM dbo.vw_unsold_cars;
*/
