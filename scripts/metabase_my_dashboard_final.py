
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TLCN - Metabase Dashboard My: 3 tabs, no filters.
Python 3.9+, standard library only.
"""

import argparse
import getpass
import json
import os
import sys
from urllib import request, error

BASE = os.getenv(
    "MB_BASE_URL", "http://localhost:3000"
).rstrip("/")

EMAIL = os.getenv(
    "MB_ADMIN_EMAIL", "admin@tlcn.local"
)

COLLECTION = (
    "MY | Dashboard phân tích nông sản (F01-F02-F06)"
)

DASHBOARD = (
    "MY | Báo cáo sản xuất và thời tiết (F01 - F02 - F06)"
)

SCHEMA = "iceberg.gold_semantic"


class Client:
    def __init__(self):
        self.token = os.getenv("MB_API_KEY", "")
        self.api_key = bool(self.token)

    def call(self, method, path, body=None):
        headers = {"Accept": "application/json"}

        if self.token:
            header = (
                "X-API-Key"
                if self.api_key
                else "X-Metabase-Session"
            )
            headers[header] = self.token

        raw = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            raw = json.dumps(
                body, ensure_ascii=False
            ).encode("utf-8")

        req = request.Request(
            BASE + path,
            data=raw,
            headers=headers,
            method=method
        )

        try:
            with request.urlopen(req, timeout=180) as resp:
                content = resp.read()
                return json.loads(content) if content else {}

        except error.HTTPError as exc:
            detail = exc.read().decode(
                "utf-8", "replace"
            )[:900]
            raise RuntimeError(
                "%s %s: HTTP %s: %s"
                % (method, path, exc.code, detail)
            ) from exc

        except error.URLError as exc:
            raise RuntimeError(
                "Không kết nối được Metabase %s: %s"
                % (BASE, exc)
            ) from exc

    def get(self, path):
        return self.call("GET", path)

    def post(self, path, body):
        return self.call("POST", path, body)

    def put(self, path, body):
        return self.call("PUT", path, body)


def chart(
    tab, key, title, display, query,
    col, row, w, h, x=None, ys=None,
    description=""
):
    settings = {}
    if x and ys:
        settings = {
            "graph.dimensions": [x],
            "graph.metrics": ys
        }
    return {
        "tab": tab,
        "key": key,
        "title": title,
        "display": display,
        "sql": query.strip(),
        "col": col,
        "row": row,
        "w": w,
        "h": h,
        "x": x,
        "ys": ys or [],
        "description": description,
        "visualization_settings": settings
    }


def cards(weather_year=2025, selected_codes=None):
    selected_codes = list(selected_codes or ["tra_vinh"])
    result = []

    def add(*args, **kwargs):
        result.append(chart(*args, **kwargs))

    # ==================================================
    # F01 - NATIONAL PRODUCTION
    # ==================================================

    # National canonical is a serving view.
    # Reconcile multiple source observations
    # at country / commodity / year grain.

    nat = f"""
WITH nat AS (
    SELECT
        CAST(p.calendar_year AS INTEGER) AS yr,
        n.m49_code AS country_code,
        n.country_name AS country,
        n.is_aggregate AS aggregate_country,
        c.commodity_code AS commodity,

        CASE
            WHEN COUNT(DISTINCT f.production_tonnes) = 1
            THEN MAX(f.production_tonnes)
        END AS prod,

        CASE
            WHEN COUNT(DISTINCT f.area_harvested_ha) = 1
            THEN MAX(f.area_harvested_ha)
        END AS area,

        COUNT(*) AS source_rows,

        COUNT(DISTINCT f.production_tonnes) > 1
            AS prod_conflict,

        COUNT(DISTINCT f.area_harvested_ha) > 1
            AS area_conflict

    FROM {SCHEMA}.production_national_canonical f
    JOIN {SCHEMA}.dim_period p
        ON f.period_key = p.period_key
    JOIN {SCHEMA}.dim_country n
        ON f.country_key = n.country_key
    JOIN {SCHEMA}.dim_commodity c
        ON f.commodity_key = c.commodity_key

    WHERE p.period_type = 'YEAR'
    GROUP BY 1, 2, 3, 4, 5
)
"""

    vn = (
        "FROM nat "
        "WHERE country_code='704' "
        "AND commodity='COFFEE'"
    )

    paired_prod = """
SUM(
    CASE
        WHEN prod IS NOT NULL AND area > 0
        THEN prod
    END
)
"""

    paired_area = """
SUM(
    CASE
        WHEN prod IS NOT NULL AND area > 0
        THEN area
    END
)
"""

    yield_formula = (
        "(%s * 1000.0 / NULLIF(%s, 0))"
        % (paired_prod, paired_area)
    )

    def kpi(expression):
        return (
            nat +
            "SELECT CAST(ROUND(%s, 2) AS DOUBLE) AS value "
            "%s AND yr=2024"
            % (expression, vn)
        )

    add(
        "F01", "p",
        "Sản lượng cà phê 2024 (tấn)",
        "scalar",
        kpi("SUM(prod)"),
        0, 3, 6, 3
    )

    add(
        "F01", "a",
        "Diện tích thu hoạch 2024 (ha)",
        "scalar",
        kpi("SUM(area)"),
        6, 3, 6, 3
    )

    add(
        "F01", "y",
        "Năng suất 2024 (kg/ha)",
        "scalar",
        kpi(yield_formula),
        12, 3, 6, 3
    )

    add(
        "F01", "g",
        "Tăng trưởng 2024/2023 (%)",
        "scalar",
        nat + """
SELECT CAST(
    ROUND(
        100.0 * (
            SUM(CASE WHEN yr=2024 THEN prod END)
            -
            SUM(CASE WHEN yr=2023 THEN prod END)
        ) /
        NULLIF(
            SUM(CASE WHEN yr=2023 THEN prod END),
            0
        ),
        2
    ) AS DOUBLE
) AS value
%s AND yr IN (2023, 2024)
""" % vn,
        18, 3, 6, 3
    )

    add(
        "F01", "trend",
        "Sản lượng cà phê Việt Nam 2015–2024",
        "line",
        nat + """
SELECT
    yr AS year,
    CAST(ROUND(SUM(prod), 1) AS DOUBLE)
        AS production_tonnes
%s AND yr BETWEEN 2015 AND 2024
GROUP BY yr
ORDER BY yr
""" % vn,
        0, 6, 24, 6,
        "year", ["production_tonnes"]
    )

    add(
        "F01", "area_trend",
        "Diện tích thu hoạch cà phê 2015–2024 (ha)",
        "line",
        nat + """
SELECT
    yr AS year,
    CAST(ROUND(SUM(area), 1) AS DOUBLE)
        AS harvested_ha
%s AND yr BETWEEN 2015 AND 2024
GROUP BY yr
ORDER BY yr
""" % vn,
        0, 12, 12, 6,
        "year", ["harvested_ha"]
    )

    add(
        "F01", "yield_trend",
        "Năng suất cà phê 2015–2024 (kg/ha)",
        "line",
        nat + """
SELECT
    yr AS year,
    CAST(ROUND(%s, 1) AS DOUBLE)
        AS yield_kg_ha
%s AND yr BETWEEN 2015 AND 2024
GROUP BY yr
ORDER BY yr
""" % (yield_formula, vn),
        12, 12, 12, 6,
        "year", ["yield_kg_ha"]
    )

    add(
        "F01", "commodities",
        "Ba mặt hàng Việt Nam năm 2024",
        "table",
        nat + """
SELECT
    commodity AS "Mặt hàng",

    CAST(ROUND(SUM(prod), 1) AS DOUBLE)
        AS "Sản lượng (tấn)",

    CAST(ROUND(SUM(area), 1) AS DOUBLE)
        AS "Diện tích thu hoạch (ha)",

    CAST(ROUND(%s, 1) AS DOUBLE)
        AS "Năng suất tính (kg/ha)"

FROM nat
WHERE country_code='704'
  AND yr=2024
  AND commodity IN ('COFFEE','RUBBER','PEPPER')
GROUP BY commodity
ORDER BY "Sản lượng (tấn)" DESC
""" % yield_formula,
        0, 20, 12, 6
    )

    # Use a table to show exactly 10 countries.
    # Avoid Metabase automatically showing "Khác (2)".

    add(
        "F01", "world",
        "Top 10 quốc gia sản xuất cà phê năm 2024",
        "table",
        nat + """
SELECT
    ROW_NUMBER() OVER (ORDER BY prod DESC)
        AS "Hạng",

    country AS "Quốc gia",

    CAST(ROUND(prod, 1) AS DOUBLE)
        AS "Sản lượng (tấn)"

FROM nat
WHERE yr=2024
  AND commodity='COFFEE'
  AND aggregate_country=false
  AND prod IS NOT NULL
ORDER BY "Hạng"
LIMIT 10
""",
        12, 20, 12, 6
    )

    add(
        "F01", "source_check",
        "Kiểm tra nguồn dữ liệu quốc gia 2024",
        "table",
        nat + """
SELECT
    commodity AS "Mặt hàng",
    source_rows AS "Dòng nguồn",

    CASE
        WHEN prod_conflict THEN 'Có'
        ELSE 'Không'
    END AS "Xung đột sản lượng",

    CASE
        WHEN area_conflict THEN 'Có'
        ELSE 'Không'
    END AS "Xung đột diện tích"

FROM nat
WHERE country_code='704'
  AND yr=2024
  AND commodity IN ('COFFEE','RUBBER','PEPPER')
ORDER BY commodity
""",
        0, 28, 24, 4
    )

    # ==================================================
    # F02 - PROVINCIAL PRODUCTION
    # ==================================================

    f02 = f"""
FROM {SCHEMA}.fact_production_provincial_canonical f
JOIN {SCHEMA}.dim_period p
    ON f.period_key=p.period_key
JOIN {SCHEMA}.dim_geography g
    ON f.geography_key=g.geography_key
JOIN {SCHEMA}.dim_commodity c
    ON f.commodity_key=c.commodity_key

WHERE p.period_type='YEAR'
  AND g.geography_level='PROVINCE'
  AND f.coverage_code='ALL_PRODUCERS'
  AND f.record_status_code='FINAL'
  AND c.commodity_code='COFFEE'
"""

    def f2k(expression):
        return (
            "SELECT %s %s AND p.calendar_year=2023"
            % (expression, f02)
        )

    add(
        "F02", "p",
        "Sản lượng các tỉnh 2023 (tấn)",
        "scalar",
        f2k("""
CAST(ROUND(SUM(f.production_tonnes), 1)
    AS DOUBLE) AS value
"""),
        0, 3, 6, 3
    )

    add(
        "F02", "a",
        "Diện tích thu hoạch 2023 (ha)",
        "scalar",
        f2k("""
CAST(ROUND(SUM(f.area_harvested_ha), 1)
    AS DOUBLE) AS value
"""),
        6, 3, 6, 3
    )

    add(
        "F02", "n",
        "Số tỉnh có số liệu sản lượng",
        "scalar",
        f2k("""
COUNT(
    DISTINCT CASE
        WHEN f.production_tonnes IS NOT NULL
        THEN g.geography_code
    END
) AS value
"""),
        12, 3, 6, 3
    )

    add(
        "F02", "pair",
        "Tỉnh đủ dữ liệu năng suất",
        "scalar",
        f2k("""
COUNT(
    DISTINCT CASE
        WHEN f.production_tonnes IS NOT NULL
         AND f.area_harvested_ha > 0
        THEN g.geography_code
    END
) AS value
"""),
        18, 3, 6, 3
    )

    add(
        "F02", "rate",
        "Tỷ lệ tỉnh đủ dữ liệu (%)",
        "scalar",
        f2k("""
CAST(
    ROUND(
        100.0 *
        COUNT(
            DISTINCT CASE
                WHEN f.production_tonnes IS NOT NULL
                 AND f.area_harvested_ha > 0
                THEN g.geography_code
            END
        ) /
        NULLIF(
            COUNT(
                DISTINCT CASE
                    WHEN f.production_tonnes IS NOT NULL
                    THEN g.geography_code
                END
            ),
            0
        ),
        1
    ) AS DOUBLE
) AS value
"""),
        0, 6, 12, 3
    )

    add(
        "F02", "conflict",
        "Nhóm xung đột sản lượng 2023",
        "scalar",
        f2k("""
COUNT_IF(f.production_tonnes_conflict) AS value
"""),
        12, 6, 12, 3
    )

    add(
        "F02", "ranking",
        "Top 10 tỉnh theo sản lượng cà phê 2023",
        "row",
        """
SELECT
    g.geography_name AS province,

    CAST(ROUND(SUM(f.production_tonnes), 1)
        AS DOUBLE) AS production_tonnes

%s
AND p.calendar_year=2023

GROUP BY g.geography_code, g.geography_name
HAVING SUM(f.production_tonnes) IS NOT NULL
ORDER BY production_tonnes DESC
LIMIT 10
""" % f02,
        0, 9, 12, 8,
        "province", ["production_tonnes"]
    )

    add(
        "F02", "paired",
        "Năng suất theo tỉnh: dữ liệu đủ hay thiếu?",
        "table",
        """
SELECT
    g.geography_name AS "Tỉnh",

    CASE
        WHEN COUNT_IF(
            f.production_tonnes IS NOT NULL
        ) > 0
        THEN 'Có'
        ELSE 'Thiếu'
    END AS "Có sản lượng",

    CASE
        WHEN COUNT_IF(
            f.area_harvested_ha > 0
        ) > 0
        THEN 'Có'
        ELSE 'Thiếu'
    END AS "Có diện tích thu hoạch",

    CAST(
        ROUND(
            SUM(
                CASE
                    WHEN f.production_tonnes IS NOT NULL
                     AND f.area_harvested_ha > 0
                    THEN f.production_tonnes
                END
            ) * 1000.0 /
            NULLIF(
                SUM(
                    CASE
                        WHEN f.production_tonnes IS NOT NULL
                         AND f.area_harvested_ha > 0
                        THEN f.area_harvested_ha
                    END
                ),
                0
            ),
            1
        ) AS DOUBLE
    ) AS "Năng suất tính (kg/ha)"

%s
AND p.calendar_year=2023

GROUP BY g.geography_code, g.geography_name
ORDER BY "Tỉnh"
""" % f02,
        12, 9, 12, 8
    )

    add(
        "F02", "coverage",
        "Số tỉnh ghi nhận sản lượng theo năm (2014–2023)",
        "bar",
        """
SELECT
    CAST(p.calendar_year AS INTEGER) AS year,

    COUNT(
        DISTINCT CASE
            WHEN f.production_tonnes IS NOT NULL
            THEN g.geography_code
        END
    ) AS province_count

%s
AND p.calendar_year BETWEEN 2014 AND 2023
GROUP BY p.calendar_year
ORDER BY year
""" % f02,
        0, 19, 12, 6,
        "year", ["province_count"]
    )

    add(
        "F02", "trend",
        "Sản lượng các tỉnh có ghi nhận (2014–2023)",
        "line",
        """
SELECT
    CAST(p.calendar_year AS INTEGER) AS year,

    CAST(ROUND(SUM(f.production_tonnes), 1)
        AS DOUBLE) AS production_tonnes

%s
AND p.calendar_year BETWEEN 2014 AND 2023
GROUP BY p.calendar_year
ORDER BY year
""" % f02,
        12, 19, 12, 6,
        "year", ["production_tonnes"]
    )

    # Compare the SAME provinces in both years.

    add(
        "F02", "paired_yoy",
        "Tăng trưởng 2022–2023: cùng tỉnh, đủ hai năm",
        "table",
        """
WITH annual AS (
    SELECT
        g.geography_code AS code,
        MAX(g.geography_name) AS province,
        p.calendar_year AS yr,
        SUM(f.production_tonnes) AS production

    %s
    AND p.calendar_year IN (2022, 2023)
    GROUP BY g.geography_code, p.calendar_year
),

panel AS (
    SELECT
        code,
        MAX(province) AS province,

        MAX(CASE WHEN yr=2022 THEN production END)
            AS p2022,

        MAX(CASE WHEN yr=2023 THEN production END)
            AS p2023

    FROM annual
    GROUP BY code
)

SELECT
    province AS "Tỉnh",

    CAST(ROUND(p2022, 1) AS DOUBLE)
        AS "2022 (tấn)",

    CAST(ROUND(p2023, 1) AS DOUBLE)
        AS "2023 (tấn)",

    CAST(
        ROUND(
            100.0 * (p2023-p2022) /
            NULLIF(p2022, 0),
            1
        ) AS DOUBLE
    ) AS "Tăng trưởng (%%)"

FROM panel
WHERE p2022 > 0
  AND p2023 IS NOT NULL
ORDER BY "2023 (tấn)" DESC
""" % f02,
        0, 27, 24, 7
    )

    add(
        "F02", "areas",
        "Diện tích trồng và thu hoạch theo tỉnh (2023)",
        "table",
        """
SELECT
    g.geography_name AS "Tỉnh",

    CAST(ROUND(SUM(f.area_planted_ha), 1)
        AS DOUBLE) AS "Diện tích trồng (ha)",

    CAST(ROUND(SUM(f.area_harvested_ha), 1)
        AS DOUBLE) AS "Diện tích thu hoạch (ha)",

    CASE
        WHEN SUM(f.area_planted_ha) IS NOT NULL
         AND SUM(f.area_harvested_ha) IS NOT NULL
        THEN 'Có đủ 2 chỉ tiêu'
        ELSE 'Thiếu chỉ tiêu'
    END AS "Tình trạng"

%s
AND p.calendar_year=2023

GROUP BY g.geography_code, g.geography_name
ORDER BY "Diện tích trồng (ha)" DESC NULLS LAST
LIMIT 20
""" % f02,
        0, 36, 12, 6
    )

    add(
        "F02", "quality",
        "Số nhóm xung đột nguồn theo năm (2014–2023)",
        "table",
        """
SELECT
    CAST(p.calendar_year AS INTEGER) AS "Năm",

    COUNT_IF(f.production_tonnes_conflict)
        AS "Xung đột sản lượng",

    COUNT_IF(f.area_planted_ha_conflict)
        AS "Xung đột diện tích trồng",

    COUNT_IF(f.area_harvested_ha_conflict)
        AS "Xung đột diện tích thu hoạch"

%s
AND p.calendar_year BETWEEN 2014 AND 2023

GROUP BY p.calendar_year
ORDER BY "Năm"
""" % f02,
        12, 36, 12, 6
    )

    # ==================================================
    # F06 - OVERVIEW OF MULTIPLE WEATHER OBSERVATION POINTS
    # ==================================================
    # This is NOT an estimate of the weather of a whole province/country.
    # Each weather_location_code is an observational point.
    # Exclude ambiguous duplicated point+day rows, never sum rainfall
    # across different observational points.
    from datetime import date

    expected_days = (date(weather_year + 1, 1, 1) - date(weather_year, 1, 1)).days

    def lit(value):
        return "'" + str(value).replace("'", "''") + "'"

    def loclabel(code):
        aliases = {
            'dak_lak': 'Đắk Lắk', 'dak_nong': 'Đắk Nông',
            'lam_dong': 'Lâm Đồng', 'gia_lai': 'Gia Lai',
            'binh_phuoc': 'Bình Phước', 'kon_tum': 'Kon Tum',
            'son_la': 'Sơn La', 'tra_vinh': 'Trà Vinh',
            'ben_tre': 'Bến Tre', 'dong_nai': 'Đồng Nai',
            'tay_ninh': 'Tây Ninh', 'binh_thuan': 'Bình Thuận',
        }
        return aliases.get(code.lower(), code.replace('_', ' ').title())

    # Always use actual codes returned from Gold at runtime.  The default
    # above exists only for --dry-run to validate SQL templates offline.
    selected_codes = list(dict.fromkeys(selected_codes))[:3]
    group = ','.join(lit(code) for code in selected_codes)
    full = (
        f"(observation_days={expected_days} AND "
        f"temperature_days={expected_days} AND rain_days={expected_days})"
    )

    weather = f"""
WITH raw AS (
    SELECT l.weather_location_code AS point_code,
           CAST(p.period_start_date AS DATE) AS day,
           w.temperature_avg_c AS temp_c,
           w.temperature_max_c AS max_temp_c,
           w.temperature_min_c AS min_temp_c,
           CASE WHEN w.precipitation_mm >= 0
                THEN w.precipitation_mm END AS rain_mm,
           w.relative_humidity_pct AS humidity_pct,
           w.wind_speed_m_s AS wind_m_s,
           CASE WHEN w.has_missing_measure THEN 1 ELSE 0 END AS missing_flag,
           COUNT(*) OVER (
               PARTITION BY l.weather_location_code, CAST(p.period_start_date AS DATE)
           ) AS rows_per_point_day
    FROM {SCHEMA}.weather_daily_canonical w
    JOIN {SCHEMA}.dim_period p ON p.period_key=w.period_key
    JOIN {SCHEMA}.dim_weather_location l
      ON l.weather_location_key=w.weather_location_key
    WHERE p.period_type='DAY' AND p.calendar_year={int(weather_year)}
),
daily AS (
    SELECT * FROM raw WHERE rows_per_point_day=1
),
point_year AS (
    SELECT point_code,
           COUNT(*) AS observation_days,
           COUNT(temp_c) AS temperature_days,
           COUNT(rain_mm) AS rain_days,
           ROUND(AVG(temp_c), 3) AS avg_temp_c,
           ROUND(SUM(rain_mm), 3) AS annual_rain_mm,
           SUM(missing_flag) AS flagged_days
    FROM daily
    GROUP BY point_code
),
complete_points AS (
    SELECT point_code FROM point_year WHERE {full}
)
"""

    add(
        'F06', 'n_points',
        f'Số điểm quan sát có dữ liệu năm {weather_year}',
        'scalar', weather + "SELECT COUNT(*) AS value FROM point_year",
        0, 3, 6, 3
    )
    add(
        'F06', 'n_complete',
        f'Số điểm đủ {expected_days} ngày nhiệt độ và lượng mưa',
        'scalar', weather + "SELECT COUNT(*) AS value FROM complete_points",
        6, 3, 6, 3
    )
    add(
        'F06', 'mean_temp',
        f'Nhiệt độ bình quân các điểm đủ ngày {weather_year} (°C)',
        'scalar', weather + """
SELECT CAST(ROUND(AVG(avg_temp_c),2) AS DOUBLE) AS value
FROM point_year WHERE point_code IN (SELECT point_code FROM complete_points)
""", 12, 3, 6, 3
    )
    add(
        'F06', 'mean_rain',
        f'Mưa bình quân mỗi điểm đủ ngày {weather_year} (mm)',
        'scalar', weather + """
SELECT CAST(ROUND(AVG(annual_rain_mm),1) AS DOUBLE) AS value
FROM point_year WHERE point_code IN (SELECT point_code FROM complete_points)
""", 18, 3, 6, 3
    )

    add(
        'F06', 'rain_top',
        f'10 điểm có tổng lượng mưa lớn nhất năm {weather_year}',
        'row', weather + """
SELECT REPLACE(point_code, '_', ' ') AS "Điểm quan sát",
       CAST(ROUND(annual_rain_mm,1) AS DOUBLE) AS "Mưa (mm)"
FROM point_year
WHERE point_code IN (SELECT point_code FROM complete_points)
ORDER BY "Mưa (mm)" DESC, "Điểm quan sát"
LIMIT 10
""", 0, 8, 12, 7, 'Điểm quan sát', ['Mưa (mm)']
    )
    add(
        'F06', 'rain_low',
        f'10 điểm có tổng lượng mưa thấp nhất năm {weather_year}',
        'row', weather + """
SELECT REPLACE(point_code, '_', ' ') AS "Điểm quan sát",
       CAST(ROUND(annual_rain_mm,1) AS DOUBLE) AS "Mưa (mm)"
FROM point_year
WHERE point_code IN (SELECT point_code FROM complete_points)
ORDER BY "Mưa (mm)" ASC, "Điểm quan sát"
LIMIT 10
""", 12, 8, 12, 7, 'Điểm quan sát', ['Mưa (mm)']
    )

    add(
        'F06', 'season_rain',
        f'Mưa bình quân mỗi điểm theo tháng năm {weather_year} (mm)',
        'bar', weather + """
, point_month AS (
   SELECT d.point_code, MONTH(d.day) AS month_number,
          SUM(d.rain_mm) AS rain_month
   FROM daily d JOIN complete_points c ON d.point_code=c.point_code
   GROUP BY d.point_code, MONTH(d.day)
)
SELECT month_number AS "Tháng",
       CAST(ROUND(AVG(rain_month),1) AS DOUBLE) AS "Mưa TB/điểm (mm)"
FROM point_month
GROUP BY month_number ORDER BY month_number
""", 0, 15, 12, 6, 'Tháng', ['Mưa TB/điểm (mm)']
    )
    add(
        'F06', 'season_temp',
        f'Nhiệt độ bình quân các điểm theo tháng năm {weather_year} (°C)',
        'line', weather + """
, point_month AS (
    SELECT d.point_code, MONTH(d.day) AS month_number,
           AVG(d.temp_c) AS avg_month_temp
    FROM daily d JOIN complete_points c ON d.point_code=c.point_code
    GROUP BY d.point_code, MONTH(d.day)
)
SELECT month_number AS "Tháng",
       CAST(ROUND(AVG(avg_month_temp),2) AS DOUBLE) AS "Nhiệt độ TB (°C)"
FROM point_month
GROUP BY month_number ORDER BY month_number
""", 12, 15, 12, 6, 'Tháng', ['Nhiệt độ TB (°C)']
    )

    # Pivot monthly weather at up to three REAL, data-qualified points.
    # Avoid ranking weather points as if they represented the full province.
    def monthly_pivot(measure, title, key, display, row):
        names = [loclabel(c) for c in selected_codes]
        # The raw data must be aggregated per point/month BEFORE pivot.
        # For comparison, use sums for rainfall and means for temperature.
        sql_measure = 'SUM(rain_mm)' if measure == 'rain' else 'AVG(temp_c)'
        selections = []
        for point, label in zip(selected_codes, names):
            selections.append(
                f"CAST(ROUND(MAX(CASE WHEN point_code={lit(point)} "
                f"THEN month_value END), 2) AS DOUBLE) AS "
                f"\"{label.replace(chr(34), '')}\""
            )
        sql = weather + f"""
, monthly_points AS (
    SELECT point_code, MONTH(day) AS month_number,
           {sql_measure} AS month_value
    FROM daily
    WHERE point_code IN ({group})
      AND point_code IN (SELECT point_code FROM complete_points)
    GROUP BY point_code, MONTH(day)
)
SELECT month_number AS "Tháng", {', '.join(selections)}
FROM monthly_points
GROUP BY month_number
ORDER BY month_number
"""
        add('F06', key, title, display, sql,
            0 if measure == 'rain' else 12, row, 12, 7,
            'Tháng', names)

    monthly_pivot(
        'rain', 'So sánh lượng mưa tháng tại các điểm tiêu biểu (mm)',
        'selected_rain', 'line', 23
    )
    monthly_pivot(
        'temp', 'So sánh nhiệt độ tháng tại các điểm tiêu biểu (°C)',
        'selected_temp', 'line', 23
    )

    add(
        'F06', 'season_humidity',
        f'Độ ẩm trung bình các điểm đủ ngày theo tháng {weather_year} (%)',
        'line', weather + """
, point_month AS (
    SELECT d.point_code, MONTH(d.day) AS month_number,
           AVG(d.humidity_pct) AS humidity_month
    FROM daily d JOIN complete_points c ON d.point_code=c.point_code
    GROUP BY d.point_code, MONTH(d.day)
)
SELECT month_number AS "Tháng",
       CAST(ROUND(AVG(humidity_month),1) AS DOUBLE) AS "Độ ẩm TB (%)"
FROM point_month GROUP BY month_number ORDER BY month_number
""", 0, 32, 12, 6, 'Tháng', ['Độ ẩm TB (%)']
    )
    add(
        'F06', 'season_wind',
        f'Tốc độ gió trung bình các điểm đủ ngày theo tháng {weather_year} (m/s)',
        'line', weather + """
, point_month AS (
    SELECT d.point_code, MONTH(d.day) AS month_number,
           AVG(d.wind_m_s) AS wind_month
    FROM daily d JOIN complete_points c ON d.point_code=c.point_code
    GROUP BY d.point_code, MONTH(d.day)
)
SELECT month_number AS "Tháng",
       CAST(ROUND(AVG(wind_month),2) AS DOUBLE) AS "Gió TB (m/s)"
FROM point_month GROUP BY month_number ORDER BY month_number
""", 12, 32, 12, 6, 'Tháng', ['Gió TB (m/s)']
    )

    add(
        'F06', 'site_table',
        f'Đối chiếu mức độ đầy đủ và điều kiện thời tiết tại các điểm năm {weather_year}',
        'table', weather + f"""
SELECT point_code AS "Điểm quan sát",
       observation_days AS "Ngày ghi nhận",
       rain_days AS "Ngày có lượng mưa",
       temperature_days AS "Ngày có nhiệt độ",
       CASE WHEN {full}
            THEN CAST(ROUND(annual_rain_mm,1) AS DOUBLE) END AS "Mưa năm (mm)",
       CASE WHEN {full}
            THEN CAST(ROUND(avg_temp_c,2) AS DOUBLE) END AS "Nhiệt độ TB (°C)",
       CASE WHEN {full} THEN 'Đủ ngày' ELSE 'Chưa đủ ngày' END AS "Điều kiện so sánh"
FROM point_year
ORDER BY observation_days DESC, point_code
""", 0, 40, 24, 8
    )

    add(
        'F06', 'source_duplicates',
        f'Số cặp điểm-ngày trùng nguồn năm {weather_year} (loại khỏi tổng hợp)',
        'scalar', weather + """
SELECT COUNT(*) AS value
FROM (
 SELECT point_code, day
 FROM raw
 WHERE rows_per_point_day > 1
 GROUP BY point_code, day
) t
""", 0, 48, 12, 3
    )
    add(
        'F06', 'coverage_rate',
        f'Tỷ lệ điểm đủ {expected_days} ngày nhiệt độ và mưa (%)',
        'scalar', weather + f"""
SELECT CAST(ROUND(100.0*(SELECT COUNT(*) FROM complete_points)
           / NULLIF(COUNT(*),0),1) AS DOUBLE) AS value
FROM point_year
""", 12, 48, 12, 3
    )

    return result


def research_cards(weather_year=2025, selected_codes=None):
    """Research-first replacement for the legacy one-year dashboard cards."""
    result = []
    def add(*args, **kwargs):
        result.append(chart(*args, **kwargs))

    nat = f"""
WITH base AS (
 SELECT p.calendar_year AS year, c.commodity_code AS commodity,
        co.country_name AS country, co.is_aggregate,
        f.country_key, f.production_tonnes AS production,
        f.area_harvested_ha AS area
 FROM {SCHEMA}.fact_production_national f
 JOIN {SCHEMA}.dim_period p ON p.period_key=f.period_key
 JOIN {SCHEMA}.dim_commodity c ON c.commodity_key=f.commodity_key
 JOIN {SCHEMA}.dim_country co ON co.country_key=f.country_key
 WHERE p.period_type='YEAR' AND p.calendar_year BETWEEN 2015 AND 2024
   AND c.commodity_code IN ('COFFEE','PEPPER','RUBBER')
   AND co.is_aggregate=false AND f.production_tonnes IS NOT NULL
   AND f.area_harvested_ha > 0
), panel AS (
 SELECT commodity, country_key FROM base GROUP BY 1,2 HAVING COUNT(DISTINCT year)=10
), fixed AS (
 SELECT b.* FROM base b JOIN panel x ON x.commodity=b.commodity AND x.country_key=b.country_key
), annual AS (
 SELECT commodity, year, SUM(production) AS production, SUM(area) AS area,
        SUM(production)*1000.0/NULLIF(SUM(area),0) AS yield_kg_ha
 FROM fixed GROUP BY 1,2
)
"""
    add('F01', 'supply_trend', 'Quy mô nguồn cung toàn cầu trên tập quốc gia cố định (2015=100)', 'line', nat + """
, indexed AS (SELECT annual.*, 100.0*production / NULLIF(MAX(CASE WHEN year=2015 THEN production END) OVER(PARTITION BY commodity),0) AS idx FROM annual)
SELECT CAST(year AS varchar) AS "Năm",
 CAST(ROUND(MAX(CASE WHEN commodity='COFFEE' THEN idx END),1) AS DOUBLE) AS "Cà phê (2015=100)",
 CAST(ROUND(MAX(CASE WHEN commodity='PEPPER' THEN idx END),1) AS DOUBLE) AS "Hồ tiêu (2015=100)",
 CAST(ROUND(MAX(CASE WHEN commodity='RUBBER' THEN idx END),1) AS DOUBLE) AS "Cao su (2015=100)"
FROM indexed GROUP BY year ORDER BY year
""", 0, 3, 24, 7, 'Năm', ['Cà phê (2015=100)', 'Hồ tiêu (2015=100)', 'Cao su (2015=100)'])
    add('F01', 'drivers', 'Nguồn tăng sản lượng Việt Nam: diện tích hay năng suất (2015–2024)', 'bar', nat + """
SELECT commodity AS "Mặt hàng",
 CAST(ROUND(100.0*(MAX(CASE WHEN year=2024 AND country='Viet Nam' THEN production END)-MAX(CASE WHEN year=2015 AND country='Viet Nam' THEN production END))/NULLIF(MAX(CASE WHEN year=2015 AND country='Viet Nam' THEN production END),0),1) AS DOUBLE) AS "Tăng sản lượng (%)",
 CAST(ROUND(100.0*(MAX(CASE WHEN year=2024 AND country='Viet Nam' THEN area END)-MAX(CASE WHEN year=2015 AND country='Viet Nam' THEN area END))/NULLIF(MAX(CASE WHEN year=2015 AND country='Viet Nam' THEN area END),0),1) AS DOUBLE) AS "Tăng diện tích (%)",
 CAST(ROUND(100.0*((SUM(CASE WHEN year=2024 AND country='Viet Nam' THEN production END)*1000.0/NULLIF(SUM(CASE WHEN year=2024 AND country='Viet Nam' THEN area END),0))-(SUM(CASE WHEN year=2015 AND country='Viet Nam' THEN production END)*1000.0/NULLIF(SUM(CASE WHEN year=2015 AND country='Viet Nam' THEN area END),0)))/NULLIF((SUM(CASE WHEN year=2015 AND country='Viet Nam' THEN production END)*1000.0/NULLIF(SUM(CASE WHEN year=2015 AND country='Viet Nam' THEN area END),0)),0),1) AS DOUBLE) AS "Tăng năng suất (%)"
FROM fixed GROUP BY commodity ORDER BY commodity""", 0, 10, 24, 7, 'Mặt hàng', ['Tăng sản lượng (%)','Tăng diện tích (%)','Tăng năng suất (%)'])
    add('F01', 'panel_coverage', 'Quốc gia đủ cặp sản lượng–diện tích suốt 2015–2024', 'table', nat + """
SELECT commodity AS "Mặt hàng", COUNT(DISTINCT country_key) AS "Số quốc gia trong tập cố định" FROM fixed GROUP BY commodity ORDER BY commodity""", 0, 17, 12, 5)
    add('F01', 'latest_rank', 'Minh họa quy mô: 10 nước sản xuất lớn nhất năm 2024', 'table', nat + """
SELECT commodity AS "Mặt hàng", country AS "Quốc gia", CAST(ROUND(production,1) AS DOUBLE) AS "Sản lượng (tấn)"
FROM (SELECT *, ROW_NUMBER() OVER(PARTITION BY commodity ORDER BY production DESC) AS r FROM fixed WHERE year=2024) t WHERE r<=10 ORDER BY commodity, r""", 12, 17, 12, 5)

    provincial = f"""
WITH base AS (
 SELECT p.calendar_year AS year, g.geography_key, g.geography_name AS province, f.production_tonnes AS production
 FROM {SCHEMA}.fact_production_provincial_canonical f
 JOIN {SCHEMA}.dim_period p ON p.period_key=f.period_key
 JOIN {SCHEMA}.dim_geography g ON g.geography_key=f.geography_key
 JOIN {SCHEMA}.dim_commodity c ON c.commodity_key=f.commodity_key
 WHERE p.period_type='YEAR' AND p.calendar_year BETWEEN 2018 AND 2023
   AND c.commodity_code='COFFEE' AND g.geography_level='PROVINCE'
   AND g.geography_version='as_published' AND f.coverage_code='ALL_PRODUCERS'
   AND f.record_status_code='FINAL' AND coalesce(f.production_tonnes_conflict,false)=false
   AND f.production_tonnes IS NOT NULL
), panel AS (SELECT geography_key FROM base GROUP BY 1 HAVING COUNT(DISTINCT year)=6), fixed AS (
 SELECT b.year, b.geography_key, b.province, b.production
 FROM base b JOIN panel p ON b.geography_key=p.geography_key
), totals AS (SELECT year, SUM(production) total FROM fixed GROUP BY year), ranks AS (
 SELECT f.*, SUM(production) OVER(PARTITION BY year ORDER BY production DESC ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) cumulative, ROW_NUMBER() OVER(PARTITION BY year ORDER BY production DESC) r FROM fixed f
)
"""
    add('F02','concentration_trend','Cà phê: sản lượng của cùng 13 tỉnh theo năm (2018–2023)','line', provincial + """
SELECT CAST(r.year AS varchar) AS "Năm", CAST(ROUND(MAX(t.total),1) AS DOUBLE) AS "Sản lượng của 13 tỉnh (tấn)" FROM ranks r JOIN totals t ON t.year=r.year GROUP BY r.year ORDER BY r.year""",0,3,12,7,'Năm',['Sản lượng của 13 tỉnh (tấn)'])
    add('F02','concentration_share','Cà phê: 3 tỉnh lớn nhất chiếm bao nhiêu phần trăm?','line', provincial + """
SELECT CAST(r.year AS varchar) AS "Năm", CAST(ROUND(100.0*MAX(CASE WHEN r.r<=3 THEN r.cumulative END)/NULLIF(MAX(t.total),0),1) AS DOUBLE) AS "Tỷ trọng 3 tỉnh lớn nhất (%)" FROM ranks r JOIN totals t ON t.year=r.year GROUP BY r.year ORDER BY r.year""",12,3,12,7,'Năm',['Tỷ trọng 3 tỉnh lớn nhất (%)'])
    add('F02','rank_change','Cà phê: thay đổi thứ hạng của cùng tập tỉnh, 2018 so với 2023','table', provincial + """
SELECT a.province AS "Tỉnh", CAST(ROUND(a.production,1) AS DOUBLE) AS "2018 (tấn)", CAST(ROUND(b.production,1) AS DOUBLE) AS "2023 (tấn)", CAST(ROUND(100.0*(b.production-a.production)/NULLIF(a.production,0),1) AS DOUBLE) AS "Tăng trưởng (%)" FROM fixed a JOIN fixed b ON a.geography_key=b.geography_key WHERE a.year=2018 AND b.year=2023 ORDER BY "2023 (tấn)" DESC""",0,10,24,7)
    add('F02','coverage','Phạm vi so sánh F02','table', provincial + """
SELECT COUNT(DISTINCT geography_key) AS "Số tỉnh cố định", MIN(year) AS "Từ năm", MAX(year) AS "Đến năm", 'Chỉ cà phê; không thay thế tổng quốc gia' AS "Lưu ý" FROM fixed""",0,17,24,4)

    weather = f"""
WITH daily AS (
 SELECT p.calendar_year AS year, p.calendar_month AS month, l.weather_location_code AS point,
        w.temperature_avg_c AS temp_c, w.precipitation_mm AS rain_mm
 FROM {SCHEMA}.weather_daily_canonical w
 JOIN {SCHEMA}.dim_period p ON p.period_key=w.period_key
 JOIN {SCHEMA}.dim_weather_location l ON l.weather_location_key=w.weather_location_key
 WHERE p.period_type='DAY' AND p.calendar_year BETWEEN 2000 AND 2025
   AND w.temperature_avg_c IS NOT NULL AND w.precipitation_mm IS NOT NULL
), point_year AS (
 SELECT year, point, AVG(temp_c) temp_c, SUM(rain_mm) rain_mm, COUNT(*) days FROM daily GROUP BY 1,2
), panel AS (SELECT point FROM point_year GROUP BY point HAVING COUNT(*)=26 AND MIN(days)>=365 AND MAX(days)<=366), annual AS (
 SELECT py.year, py.point, py.temp_c, py.rain_mm, py.days
 FROM point_year py JOIN panel p ON py.point=p.point
), monthly AS (
 SELECT d.month, d.point, AVG(d.temp_c) temp_c, SUM(d.rain_mm) rain_mm
 FROM daily d JOIN panel p ON d.point=p.point
 GROUP BY d.month, d.point
)
"""
    add('F06','annual_trend','Nhiệt độ trung bình của 63 điểm theo năm (2000–2025)','line', weather + """
SELECT CAST(year AS varchar) AS "Năm", CAST(ROUND(AVG(temp_c),2) AS DOUBLE) AS "Nhiệt độ trung bình (°C)" FROM annual GROUP BY year ORDER BY year""",0,3,12,7,'Năm',['Nhiệt độ trung bình (°C)'])
    add('F06','annual_rain','Lượng mưa trung bình của mỗi điểm theo năm (2000–2025)','line', weather + """
SELECT CAST(year AS varchar) AS "Năm", CAST(ROUND(AVG(rain_mm),1) AS DOUBLE) AS "Mưa trung bình mỗi điểm (mm/năm)" FROM annual GROUP BY year ORDER BY year""",12,3,12,7,'Năm',['Mưa trung bình mỗi điểm (mm/năm)'])
    add('F06','seasonality','Mùa nhiệt độ điển hình trong năm (trung bình 2000–2025)','line', weather + """
SELECT month AS "Tháng", CAST(ROUND(AVG(temp_c),2) AS DOUBLE) AS "Nhiệt độ trung bình (°C)" FROM monthly GROUP BY month ORDER BY month""",0,10,12,7,'Tháng',['Nhiệt độ trung bình (°C)'])
    add('F06','seasonal_rain','Mùa mưa điển hình trong năm (trung bình 2000–2025)','bar', weather + """
SELECT month AS "Tháng", CAST(ROUND(AVG(rain_mm),1) AS DOUBLE) AS "Mưa trung bình mỗi điểm (mm/tháng)" FROM monthly GROUP BY month ORDER BY month""",12,10,12,7,'Tháng',['Mưa trung bình mỗi điểm (mm/tháng)'])
    add('F06','variability','Biến động giữa năm của các điểm quan sát (2000–2025)','table', weather + """
SELECT point AS "Điểm quan sát", CAST(ROUND(stddev_samp(temp_c),2) AS DOUBLE) AS "Độ lệch chuẩn nhiệt độ năm (°C)", CAST(ROUND(stddev_samp(rain_mm),1) AS DOUBLE) AS "Độ lệch chuẩn mưa năm (mm)" FROM annual GROUP BY point ORDER BY "Độ lệch chuẩn mưa năm (mm)" DESC LIMIT 15""",0,17,24,7)
    return result


def cards_final(weather_year=2025, selected_codes=None):
    """Final research dashboard: F01 supply, F02 local panels, F06 climate exposure."""
    result = [c for c in research_cards(weather_year, selected_codes) if c['tab'] == 'F01']
    def add(*args, **kwargs): result.append(chart(*args, **kwargs))
    local = f"""
WITH raw AS (
 SELECT c.commodity_code commodity, p.calendar_year year, g.geography_key, g.geography_name province, f.production_tonnes production
 FROM {SCHEMA}.fact_production_provincial_canonical f JOIN {SCHEMA}.dim_period p ON p.period_key=f.period_key JOIN {SCHEMA}.dim_geography g ON g.geography_key=f.geography_key JOIN {SCHEMA}.dim_commodity c ON c.commodity_key=f.commodity_key
 WHERE p.period_type='YEAR' AND p.calendar_year BETWEEN 2020 AND 2023 AND g.geography_level='PROVINCE' AND g.geography_version='as_published' AND f.coverage_code='ALL_PRODUCERS' AND f.record_status_code='FINAL' AND coalesce(f.production_tonnes_conflict,false)=false AND f.production_tonnes IS NOT NULL AND c.commodity_code IN ('COFFEE','PEPPER','RUBBER')
), panel AS (SELECT commodity, geography_key FROM raw GROUP BY 1,2 HAVING count(DISTINCT year)=4), b AS (SELECT r.* FROM raw r JOIN panel q ON r.commodity=q.commodity AND r.geography_key=q.geography_key), annual AS (SELECT commodity,year,sum(production) production FROM b GROUP BY 1,2), idx AS (SELECT *,100.0*production/nullif(max(CASE WHEN year=2020 THEN production END) OVER(PARTITION BY commodity),0) value FROM annual)
"""
    add('F02','local_index','Sản lượng địa phương của ba mặt hàng thay đổi thế nào? (2020 = 100)','line',local+"""SELECT CAST(year AS varchar) AS "Năm",CAST(round(max(CASE WHEN commodity='COFFEE' THEN value END),1) AS DOUBLE) AS "Cà phê",CAST(round(max(CASE WHEN commodity='PEPPER' THEN value END),1) AS DOUBLE) AS "Hồ tiêu",CAST(round(max(CASE WHEN commodity='RUBBER' THEN value END),1) AS DOUBLE) AS "Cao su" FROM idx GROUP BY year ORDER BY year""",0,3,24,7,'Năm',['Cà phê','Hồ tiêu','Cao su'])
    add('F02','local_coverage','Phạm vi địa phương được theo dõi','table',local+"""SELECT commodity AS "Mặt hàng",count(DISTINCT geography_key) AS "Số tỉnh",'2020–2023' AS "Giai đoạn" FROM b GROUP BY commodity ORDER BY commodity""",0,10,24,5)
    add('F02','local_change','Địa phương nào tăng hoặc giảm sản lượng từ 2020 đến 2023?','table',local+"""SELECT commodity AS "Mặt hàng",province AS "Tỉnh",CAST(round(max(CASE WHEN year=2020 THEN production END),1) AS DOUBLE) AS "2020 (tấn)",CAST(round(max(CASE WHEN year=2023 THEN production END),1) AS DOUBLE) AS "2023 (tấn)",CAST(round(100.0*(max(CASE WHEN year=2023 THEN production END)-max(CASE WHEN year=2020 THEN production END))/nullif(max(CASE WHEN year=2020 THEN production END),0),1) AS DOUBLE) AS "Thay đổi (%)" FROM b GROUP BY commodity,province ORDER BY commodity,"Thay đổi (%)" DESC""",0,15,24,8)
    add('F02','coffee_concentration','Ba tỉnh nào quyết định tỷ trọng nguồn cung cà phê?','bar',local+"""SELECT CAST(year AS varchar) AS "Năm",CAST(round(100.0*sum(CASE WHEN province='Đắk Lắk' THEN production END)/sum(production),1) AS DOUBLE) AS "Đắk Lắk",CAST(round(100.0*sum(CASE WHEN province='Đắk Nông' THEN production END)/sum(production),1) AS DOUBLE) AS "Đắk Nông",CAST(round(100.0*sum(CASE WHEN province='Gia Lai' THEN production END)/sum(production),1) AS DOUBLE) AS "Gia Lai",CAST(round(100.0*sum(CASE WHEN province NOT IN ('Đắk Lắk','Đắk Nông','Gia Lai') THEN production END)/sum(production),1) AS DOUBLE) AS "10 tỉnh còn lại" FROM b WHERE commodity='COFFEE' GROUP BY year ORDER BY year""",0,23,24,6,'Năm',['Đắk Lắk','Đắk Nông','Gia Lai','10 tỉnh còn lại'])
    result[-1]['visualization_settings']['stackable.stack_type'] = 'stacked'
    # F06: Coffee weather deep-dive (2018-2023, complete-series provinces vs 2000-2023 baseline)
    coffee_climate = f"""
WITH raw AS (
 SELECT c.commodity_code commodity, p.calendar_year year, g.geography_key, g.geography_name province, f.production_tonnes production
 FROM {SCHEMA}.fact_production_provincial_canonical f
 JOIN {SCHEMA}.dim_period p ON p.period_key=f.period_key
 JOIN {SCHEMA}.dim_geography g ON g.geography_key=f.geography_key
 JOIN {SCHEMA}.dim_commodity c ON c.commodity_key=f.commodity_key
 WHERE p.period_type='YEAR' AND p.calendar_year BETWEEN 2018 AND 2023
   AND g.geography_level='PROVINCE' AND g.geography_version='as_published'
   AND f.coverage_code='ALL_PRODUCERS' AND f.record_status_code='FINAL'
   AND coalesce(f.production_tonnes_conflict,false)=false
   AND f.production_tonnes IS NOT NULL AND c.commodity_code='COFFEE'
), panel AS (
 SELECT geography_key FROM raw GROUP BY 1 HAVING count(DISTINCT year)=6
), b AS (
 SELECT r.* FROM raw r JOIN panel q ON r.geography_key=q.geography_key
), map(province,code) AS (
 VALUES ('Bình Phước','binh_phuoc'),('Bình Thuận','binh_thuan'),('Gia Lai','gia_lai'),('Khánh Hòa','khanh_hoa'),('Kon Tum','kon_tum'),('Nghệ An','nghe_an'),('Phú Yên','phu_yen'),('Quảng Trị','quang_tri'),('Sơn La','son_la'),('Điện Biên','dien_bien'),('Đắk Lắk','dak_lak'),('Đắk Nông','dak_nong'),('Đồng Nai','dong_nai'),('Lâm Đồng','lam_dong')
), weather AS (
 SELECT p.calendar_year year, l.weather_location_code code, avg(w.temperature_avg_c) temp, sum(w.precipitation_mm) rain
 FROM {SCHEMA}.weather_daily_canonical w
 JOIN {SCHEMA}.dim_period p ON p.period_key=w.period_key
 JOIN {SCHEMA}.dim_weather_location l ON l.weather_location_key=w.weather_location_key
 WHERE p.period_type='DAY' AND p.calendar_year BETWEEN 2000 AND 2023
 GROUP BY 1,2
), stats AS (
 SELECT code, avg(temp) mt, stddev_samp(temp) st, avg(rain) mr, stddev_samp(rain) sr FROM weather GROUP BY code
), joined AS (
 SELECT b.*, w.temp, w.rain, s.mt, (w.temp-s.mt)/nullif(s.st,0) ztemp, (w.rain-s.mr)/nullif(s.sr,0) zrain
 FROM b JOIN map m ON b.province=m.province JOIN weather w ON w.code=m.code AND w.year=b.year JOIN stats s ON s.code=m.code
)
"""

    coffee_leaders = [
        ('Đắk Lắk', "province='Đắk Lắk'"),
        ('Đắk Nông', "province='Đắk Nông'"),
        ('Gia Lai', "province='Gia Lai'"),
    ]
    coffee_other = "province NOT IN ('Đắk Lắk','Đắk Nông','Gia Lai')"
    # Use AVG for the remaining provinces; keep aggregation visible and
    # auditable in SQL across the 2018-2023 coffee panel.
    for key, title, measure, decimals, col in [
        ('coffee_temperature', 'Nhiệt độ các tỉnh cà phê trọng điểm (2018–2023, °C)', 'temp', 2, 0),
        ('coffee_rainfall', 'Lượng mưa các tỉnh cà phê trọng điểm (2018–2023, mm)', 'rain', 1, 12),
    ]:
        named = ','.join(
            "CAST(round(max(CASE WHEN province='%s' THEN %s END),%s) AS DOUBLE) AS \"%s\""
            % (province, measure, decimals, province)
            for province, _ in coffee_leaders
        )
        sql = coffee_climate + """SELECT CAST(year AS varchar) AS "Năm",%s,
 CAST(round(avg(CASE WHEN %s THEN %s END),%s) AS DOUBLE) AS "Trung bình các tỉnh còn lại"
FROM joined GROUP BY year ORDER BY year""" % (
            named, coffee_other, measure, decimals)
        add('F06', key, title, 'line', sql, col, 3, 12, 6, 'Năm',
            ['Đắk Lắk', 'Đắk Nông', 'Gia Lai', 'Trung bình các tỉnh còn lại'])

    add('F06', 'coffee_hot_regions',
        'Chi tiết các tỉnh cà phê: mức lệch nhiệt độ và năm nóng bất thường (2018–2023)',
        'table', coffee_climate + """
, prod23 AS (SELECT sum(CASE WHEN year=2023 THEN production END) total_2023 FROM joined)
SELECT j.province AS "Tỉnh",
 CASE WHEN j.province IN ('Đắk Lắk','Đắk Nông','Gia Lai') THEN 'Đầu tàu (Top 3)' ELSE 'Các tỉnh còn lại' END AS "Nhóm",
 CAST(round(100.0*max(CASE WHEN j.year=2023 THEN j.production END)/nullif(max(p23.total_2023),0),2) AS DOUBLE) AS "Tỷ trọng SL 2023 (%)",
 CAST(round(max(j.mt),2) AS DOUBLE) AS "TB lịch sử (°C)",
 CAST(round(max(j.ztemp),2) AS DOUBLE) AS "Lệch cao nhất (SD)",
 coalesce(nullif(array_join(array_agg(CASE WHEN j.ztemp>=1 THEN CAST(j.year AS varchar) || ' (+' || CAST(CAST(j.ztemp AS decimal(10,2)) AS varchar) || ' SD)' END ORDER BY j.year), ', '), ''), 'Không có') AS "Năm nóng bất thường (≥ +1 SD)"
FROM joined j CROSS JOIN prod23 p23
GROUP BY j.province
ORDER BY max(CASE WHEN j.year=2023 THEN j.production END) DESC""",
        0, 9, 24, 9)
    return result

cards = cards_final

NOTES = {
    'F01': [
        (0, '**BÀI TOÁN — NGUỒN CUNG QUỐC GIA:** '
            'Cà phê Việt Nam năm 2024, xu hướng 2015–2024; '
            'đối chiếu diện tích, sản lượng, năng suất và mặt hàng.'),
        (18, '**CÁCH ĐỌC:** Sản lượng đo quy mô; diện tích phản ánh '
             'quy mô thu hoạch; năng suất = sản lượng hợp lệ × 1.000 / '
             'diện tích tương ứng. Không cộng năng suất trực tiếp.')
    ],
    'F02': [
        (0, '**BÀI TOÁN — VÙNG NGUYÊN LIỆU CÀ PHÊ:** '
            'Xếp hạng tỉnh có sản lượng, đánh giá mức độ tập trung '
            'và khả năng so sánh năng suất trong năm 2023.'),
        (17, '**GIỚI HẠN:** Tập tỉnh có dữ liệu thay đổi theo năm; '
             'chỉ đối chiếu tăng trưởng cùng tỉnh có cả 2022 và 2023. '
             'Tổng các tỉnh được ghi nhận không mặc nhiên là tổng cả nước.'),
        (34, '**CHẤT LƯỢNG:** Năng suất chỉ tính khi sản lượng và diện '
             'tích thu hoạch cùng hợp lệ; thiếu chỉ tiêu không thay bằng 0.')
    ],
    'F06': [
        (0, '**BÀI TOÁN — TỔNG QUAN THỜI TIẾT:** So sánh các điểm '
            'quan sát có số liệu trong Gold, không chỉ Trà Vinh. '
            'Tổng lượng mưa năm chỉ tính tại từng điểm đủ ngày; '
            'KPI mưa chung là TRUNG BÌNH của các điểm đủ ngày, '
            'không phải tổng mưa của cả tỉnh hay cả nước.'),
        (6, '**PHẠM VI:** Mỗi điểm là tọa độ/ô lưới quan sát, '
            'chưa được xác thực là giá trị đại diện cho một tỉnh. '
            'Chỉ sử dụng các điểm có đủ toàn bộ ngày trong năm '
            'để tính bình quân và so sánh mưa năm.'),
        (21, '**ĐẶC ĐIỂM MÙA VỤ:** So sánh mưa và nhiệt độ theo tháng '
             'trên cùng tập điểm đủ dữ liệu. Các đường chi tiết phía '
             'dưới dùng các điểm tồn tại thực tế được tự động lựa chọn.'),
        (30, '**ĐIỂM TIÊU BIỂU:** Ưu tiên mã điểm có tên giống những '
             'địa danh vùng nguyên liệu nếu có; đây chỉ là gợi ý '
             'trình bày, chưa phải phép ghép địa lý chính thức với F02.'),
        (38, '**KIỂM SOÁT DỮ LIỆU:** Loại các cặp điểm-ngày có '
             'nhiều bản ghi nguồn chưa phân giải, không tự lấy trung bình '
             'để che trùng lặp; bảng tổng hợp cho thấy phạm vi thiếu.')
    ]
}

NOTES = {
    'F01': [(0, '**CÂU HỎI:** nguồn cung cà phê, hồ tiêu và cao su trên thế giới thay đổi ra sao trong 2015–2024? Chỉ dùng các quốc gia có đủ số liệu cả 10 năm để so sánh công bằng.'),
            (22, '**CÁCH ĐỌC BIỂU ĐỒ ĐẦU:** lấy sản lượng năm 2015 của mỗi mặt hàng làm mốc 100. Ví dụ: năm 2024 bằng 124 nghĩa là sản lượng cao hơn 24% so với năm 2015; 90 nghĩa là thấp hơn 10%. Chỉ số giúp so sánh tốc độ thay đổi, không phải số tấn.')],
    'F02': [(0, '**CÂU HỎI:** nguồn cung địa phương của cà phê, hồ tiêu và cao su thay đổi thế nào từ 2020 đến 2023?'),
            (29, '* Cột chồng cho biết phần sản lượng cà phê của Đắk Lắk, Đắk Nông, Gia Lai và 10 tỉnh còn lại trong từng năm.\n* Bảng biến động xếp từng mặt hàng từ tỉnh tăng mạnh đến tỉnh giảm sâu.\n* Phân tích chỉ áp dụng cho các tỉnh theo dõi đủ 2020–2023, không thay thế tổng sản lượng quốc gia.')],
    'F06': [(0, '**CÂU HỎI:** điều kiện nhiệt độ, lượng mưa và mức độ phơi lộ nóng bất thường tại các tỉnh trồng cà phê (2018–2023) thay đổi như thế nào so với lịch sử 2000–2023?'),
            (18, '* “Vùng nóng bất thường” là tỉnh có nhiệt độ năm cao hơn mức trung bình 2000–2023 của chính tỉnh đó từ 1 độ lệch chuẩn (+1 SD) trở lên.\n* Giai đoạn 2018–2023 (nhóm tỉnh đủ chuỗi số liệu): Đắk Lắk, Đắk Nông, Gia Lai (>91% sản lượng 2023) chưa vượt +1 SD; các năm nóng bất thường chỉ rơi vào Sơn La, Bình Thuận, Khánh Hòa, Phú Yên, Đồng Nai, Quảng Trị và Nghệ An.\n* Đây là chỉ báo mức độ phơi lộ rủi ro nhiệt, không kết luận trực tiếp nhiệt độ làm tăng hay giảm sản lượng.')]
}

TABS = [
    ('F01', '01 · Sản xuất quốc gia'),
    ('F02', '02 · Vùng nguyên liệu'),
    ('F06', '03 · Rủi ro khí hậu nguồn cung')
]


def listing(response):
    if isinstance(response, dict):
        return response.get('data', [])
    return response


def login(api):
    """Be explicit if port 3000 actually belongs to a different app."""
    try:
        result = api.get('/api/health')
    except RuntimeError as exc:
        raise RuntimeError(
            'Không thấy Metabase tại %s. Kiểm tra Docker/port bằng '
            '`docker compose ps metabase`, `docker compose port metabase 3000`. '
            'Nếu hiện HTTP 404 của Rails thì port đang trỏ sang ứng dụng khác. %s'
            % (BASE, exc)
        ) from exc
    if not isinstance(result, dict) or result.get('status') != 'ok':
        raise RuntimeError('Cổng %s không có health response chuẩn Metabase: %s'
                           % (BASE, str(result)[:250]))
    if api.api_key:
        api.get('/api/user/current')
        return
    password = os.getenv('MB_ADMIN_PASSWORD') or getpass.getpass('Mật khẩu Metabase admin: ')
    session = api.post('/api/session', {'username': EMAIL, 'password': password})
    api.token = session['id']
    api.get('/api/user/current')


def find_db(api):
    override = os.getenv('MB_DATABASE_ID')
    if override:
        return int(override)
    rows = listing(api.get('/api/database'))
    matches = [d for d in rows if d.get('engine') in ('starburst', 'trino')]
    if not matches:
        raise RuntimeError('Chưa có database engine Starburst/Trino trong Metabase.')
    gold = [d for d in matches if 'gold' in d.get('name', '').lower()]
    if gold:
        return gold[0]['id']
    if len(matches) == 1:
        return matches[0]['id']
    raise RuntimeError('Có nhiều database Trino. Đặt MB_DATABASE_ID để chọn đúng Gold.')


def run_sql(api, dbid, sql):
    res = api.post('/api/dataset', {
        'database': dbid,
        'type': 'native',
        'native': {'query': sql, 'template-tags': {}}
    })
    if res.get('error') or res.get('status') not in ('completed', None):
        raise RuntimeError('Trino không thực thi được SQL: %s' %
                           str(res.get('error') or res.get('status') or res)[:550])
    if not isinstance(res.get('data'), dict):
        raise RuntimeError('Trino không trả về kết quả dạng bảng.')
    return res['data']


def choose_weather_points(api, dbid, year):
    """Find actual qualifying sites, never assume an arbitrary location exists."""
    from datetime import date
    expected = (date(year + 1, 1, 1) - date(year, 1, 1)).days
    sql = '''
WITH samples AS (
    SELECT l.weather_location_code AS code,
           CAST(p.period_start_date AS DATE) AS day,
           w.temperature_avg_c AS t,
           CASE WHEN w.precipitation_mm >= 0
                THEN w.precipitation_mm END AS rain,
           COUNT(*) OVER (
              PARTITION BY l.weather_location_code, CAST(p.period_start_date AS DATE)
           ) AS versions
    FROM iceberg.gold_semantic.weather_daily_canonical w
    JOIN iceberg.gold_semantic.dim_period p ON p.period_key=w.period_key
    JOIN iceberg.gold_semantic.dim_weather_location l
      ON l.weather_location_key=w.weather_location_key
    WHERE p.period_type='DAY' AND p.calendar_year=%s
)
SELECT code,
       COUNT(*) AS days,
       COUNT(t) AS temp_days,
       COUNT(rain) AS rain_days
FROM samples
WHERE versions=1
GROUP BY code
ORDER BY code
''' % int(year)
    data = run_sql(api, dbid, sql)
    locations = []
    for row in data.get('rows', []):
        if len(row) < 4:
            continue
        code, days, tdays, rdays = row[:4]
        if code and days == expected and tdays == expected and rdays == expected:
            locations.append(str(code))
    if not locations:
        raise RuntimeError(
            'F06 chưa có điểm nào đủ %d/%d ngày nhiệt độ và lượng mưa trong '
            'năm %s. Không tự tạo KPI hay so sánh sai. Hãy xem năm dữ liệu '
            'khác bằng --weather-year YYYY.' % (expected, expected, year)
        )
    priority = ['dak_lak', 'lam_dong', 'gia_lai', 'dak_nong', 'binh_phuoc',
                'kon_tum', 'dong_nai', 'son_la', 'tay_ninh', 'binh_thuan']

    def rank(code):
        norm = code.lower().replace('-', '_')
        return (min([i for i, name in enumerate(priority) if name in norm] or [100]), norm)

    selected = sorted(locations, key=rank)[:3]
    print('F06 / %s: %d điểm đủ %d ngày; ví dụ đối chiếu: %s' %
          (year, len(locations), expected, ', '.join(selected)), flush=True)
    print('Lưu ý: mã điểm quan sát không được suy ra là đại diện cả tỉnh.', flush=True)
    return selected


def validate_queries(api, dbid, catalog, full=False):
    if full:
        selected = catalog
    else:
        keys = {
            ('F01', 'supply_trend'), ('F01', 'drivers'),
            ('F02', 'local_index'), ('F02', 'local_change'),
            ('F06', 'coffee_temperature'), ('F06', 'coffee_hot_regions')
        }
        selected = [c for c in catalog if (c['tab'], c['key']) in keys]
    for i, c in enumerate(selected, 1):
        data = run_sql(api, dbid, c['sql'])
        names = {str(x.get('name', '')).lower() for x in data.get('cols', [])}
        expected = ([c['x']] if c['x'] else []) + c['ys']
        missing = [col for col in expected if col.lower() not in names]
        if missing:
            raise RuntimeError('Card %s / %s thiếu cột %s (có %s)' %
                               (c['tab'], c['key'], missing, names))
        print('  [%02d/%02d] %s %-22s %s dòng' %
              (i, len(selected), c['tab'], c['key'], len(data.get('rows', []))),
              flush=True)
    print('✓ Trino đã kiểm tra %s/%s câu SQL.' % (len(selected), len(catalog)))


def ensure_collection(api):
    for col in listing(api.get('/api/collection')):
        if col.get('name') == COLLECTION:
            return col['id']
    return api.post('/api/collection', {'name': COLLECTION})['id']


LEGACY_TITLES = {
    ('F01', 'p'): 'Sản lượng cà phê Việt Nam 2024 (tấn)',
    ('F01', 'y'): 'Năng suất tính từ cặp dữ liệu 2024 (kg/ha)',
    ('F01', 'g'): 'Tăng trưởng sản lượng 2024/2023 (%)',
    ('F02', 'p'): 'Sản lượng ghi nhận từ các tỉnh 2023 (tấn)',
    ('F02', 'a'): 'Diện tích thu hoạch có số liệu 2023 (ha)',
    ('F02', 'pair'): 'Số tỉnh đủ cặp sản lượng/diện tích',
    ('F02', 'rate'): 'Tỷ lệ tỉnh đủ dữ liệu tính năng suất (%)',
    ('F02', 'conflict'): 'Số trường hợp xung đột sản lượng 2023',
    ('F06', 'coffee_temperature'): 'Nhiệt độ nhóm 13 tỉnh cà phê (2018–2023, °C)',
    ('F06', 'coffee_rainfall'): 'Lượng mưa nhóm 13 tỉnh cà phê (2018–2023, mm)',
    ('F06', 'coffee_hot_regions'): 'Chi tiết 13 tỉnh cà phê: mức lệch nhiệt độ và các năm nóng bất thường (2018–2023)',
}


def upsert_questions(api, cid, dbid, catalog):
    items = listing(api.get('/api/collection/%s/items?limit=1000' % cid))
    by_name = {x.get('name'): x for x in items
               if x.get('model') in ('card', None) and x.get('id')}
    saved = {}
    for c in catalog:
        settings = c['visualization_settings']
        body = {
            'name': c['title'],
            'description': 'MY - %s / %s. %s' %
                           (c['tab'], c['key'], c.get('description', '')),
            'collection_id': cid,
            'display': c['display'],
            'visualization_settings': settings,
            'dataset_query': {
                'database': dbid,
                'type': 'native',
                'native': {'query': c['sql'], 'template-tags': {}}
            }
        }
        prior = (by_name.get(c['title']) or
                 by_name.get(LEGACY_TITLES.get((c['tab'], c['key']))))
        if prior:
            api.put('/api/card/%s' % prior['id'], body)
            saved[(c['tab'], c['key'])] = prior['id']
        else:
            created = api.post('/api/card', body)
            saved[(c['tab'], c['key'])] = created['id']
            by_name[c['title']] = created
    return saved


def upsert_dashboard(api, cid, catalog, card_ids, year):
    old = next((d for d in listing(api.get('/api/dashboard'))
                if d.get('name') == DASHBOARD), None)
    if old:
        dash = api.get('/api/dashboard/%s' % old['id'])
    else:
        new = api.post('/api/dashboard', {
            'name': DASHBOARD,
            'collection_id': cid,
            'description': 'Một dashboard ba tab, không bộ lọc.'
        })
        dash = api.get('/api/dashboard/%s' % new['id'])

    old_tabs = {t['name']: t['id'] for t in dash.get('tabs', [])}
    tabid = {code: old_tabs.get(title, -10 - i)
             for i, (code, title) in enumerate(TABS)}
    tabs = [{'id': tabid[code], 'name': title} for code, title in TABS]

    # Recreate layout entries on each apply. This keeps the one dashboard
    # idempotent while removing stale per-dashcard display overrides.
    layout = []
    tempid = -100
    for tab, _ in TABS:
        for row, note in NOTES[tab]:
            tempid -= 1
            note_h = 4 if tab == 'F06' and row > 0 else 2
            layout.append({
                'id': tempid,
                'card_id': None,
                'dashboard_tab_id': tabid[tab],
                'row': row, 'col': 0,
                'size_x': 24, 'size_y': note_h,
                'parameter_mappings': [],
                'visualization_settings': {
                    'virtual_card': {'display': 'text'},
                    'text': note
                }
            })
    for c in catalog:
        tempid -= 1
        card_id = card_ids[(c['tab'], c['key'])]
        tid = tabid[c['tab']]
        layout.append({
            'id': tempid,
            'card_id': card_id,
            'dashboard_tab_id': tid,
            'row': c['row'], 'col': c['col'],
            'size_x': c['w'], 'size_y': c['h'],
            'parameter_mappings': [],
        })
    api.put('/api/dashboard/%s' % dash['id'], {
        'name': DASHBOARD,
        'description': 'Ba bài phân tích nhiều năm: năng lực cung quốc gia, '
                       'vùng nguyên liệu và điều kiện thời tiết. Không có bộ lọc; '
                       'không suy diễn quan hệ nhân quả.',
        'collection_id': cid,
        'parameters': [],
        'tabs': tabs,
        'dashcards': layout
    })
    final = api.get('/api/dashboard/%s' % dash['id'])
    n_tabs = len(final.get('tabs', []))
    n_cards = sum(1 for c in final.get('dashcards', []) if c.get('card_id'))
    if n_tabs != 3 or n_cards != len(catalog):
        raise RuntimeError('Metabase trả về %s tab, %s/%s cards.' %
                           (n_tabs, n_cards, len(catalog)))
    print('\n✓ Hoàn tất: %s tab, %s câu hỏi, 0 bộ lọc.' %
          (n_tabs, n_cards), flush=True)
    print('✓ Mở dashboard: %s/dashboard/%s' % (BASE, dash['id']))
    print('Không sửa Gold; không commit; không push.')


def check_catalog(catalog):
    keys = [(c['tab'], c['key']) for c in catalog]
    assert len(keys) == len(set(keys)), 'Trùng khóa Question'
    for c in catalog:
        assert c['col'] >= 0 and c['col'] + c['w'] <= 24, c['key']
        assert c['row'] >= 0 and c['h'] > 0, c['key']
        assert c['sql'].strip().upper().startswith(('SELECT', 'WITH')), c['key']
        assert '{{' not in c['sql'] and '[[' not in c['sql'], c['key']
    # Check overlap between cards/text blocks within each tab.
    boxes = []
    for c in catalog:
        boxes.append((c['tab'], c['key'], c['col'], c['row'], c['w'], c['h']))
    for tab in NOTES:
        for row, _ in NOTES[tab]:
            note_h = 4 if tab == 'F06' and row > 0 else 2
            boxes.append((tab, 'NOTE:%d' % row, 0, row, 24, note_h))
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            if a[0] != b[0]:
                continue
            overlap = (a[2] < b[2]+b[4] and b[2] < a[2]+a[4] and
                       a[3] < b[3]+b[5] and b[3] < a[3]+a[5])
            if overlap:
                raise ValueError('Bố cục %s: %s đè lên %s' % (a[0], a[1], b[1]))


def diagnose_dashboard(api):
    """Read-only evidence for dashboard-only rendering failures."""
    rows = listing(api.get('/api/dashboard'))
    dashboard = next((item for item in rows if item.get('name') == DASHBOARD), None)
    if not dashboard:
        raise RuntimeError('Không tìm thấy dashboard cần chẩn đoán: %s' % DASHBOARD)
    detail = api.get('/api/dashboard/%s' % dashboard['id'])
    print('DASHBOARD_DIAGNOSIS_START')
    print('dashboard_id=%s tabs=%s dashcards=%s' % (
        detail.get('id'), len(detail.get('tabs', [])), len(detail.get('dashcards', []))))
    for dashcard in detail.get('dashcards', []):
        card_id = dashcard.get('card_id')
        if not card_id:
            continue
        card = api.get('/api/card/%s' % card_id)
        print(json.dumps({
            'dashcard_id': dashcard.get('id'),
            'tab_id': dashcard.get('dashboard_tab_id'),
            'card_id': card_id,
            'name': card.get('name'),
            'display': card.get('display'),
            'dashcard_visualization_settings': dashcard.get('visualization_settings'),
            'card_visualization_settings': card.get('visualization_settings'),
            'has_dataset_query': bool(card.get('dataset_query')),
        }, ensure_ascii=False, sort_keys=True))
    print('DASHBOARD_DIAGNOSIS_END')


def main():
    parser = argparse.ArgumentParser(
        description='Metabase: F01 + F02 + F06 tổng quan, 3 tab, không bộ lọc.'
    )
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--dry-run', action='store_true', help='Chỉ kiểm tra Python và bố cục; không cần Docker.')
    modes.add_argument('--verify', action='store_true', help='Kiểm tra một tập truy vấn live; không cập nhật dashboard.')
    modes.add_argument('--verify-all', action='store_true', help='Kiểm tra tất cả truy vấn live; không cập nhật.')
    modes.add_argument('--apply', action='store_true', help='Kiểm tra và tạo/cập nhật Metabase.')
    modes.add_argument('--diagnose-dashboard', action='store_true',
                       help='Chỉ đọc metadata dashboard/dashcard để chẩn đoán lỗi hiển thị.')
    parser.add_argument('--weather-year', type=int, default=2025,
                        help='Năm F06. Mặc định 2025 là năm báo cáo trước.')
    args = parser.parse_args()
    if args.weather_year < 1990 or args.weather_year > 2100:
        parser.error('Năm thời tiết không hợp lệ.')

    if args.dry_run:
        catalog = cards(args.weather_year, selected_codes=['tra_vinh'])
        check_catalog(catalog)
        print('✓ Kiểm tra tĩnh: %s Questions / 3 tab / không bộ lọc.' % len(catalog))
        print('✓ Danh sách điểm trong dry-run chỉ là mẫu kiểm tra cú pháp; '
              'khi chạy live sẽ tự đọc các điểm có dữ liệu trong Trino.')
        return

    api = Client()
    login(api)
    if args.diagnose_dashboard:
        diagnose_dashboard(api)
        return
    dbid = find_db(api)
    # F06 now uses the fixed, verified province-to-weather mapping in
    # cards_final; do not execute the legacy 63-point weather explorer.
    catalog = cards(args.weather_year)
    check_catalog(catalog)
    print('Đã chuẩn bị %s Questions, database ID %s.' % (len(catalog), dbid), flush=True)
    # Never write a partial dashboard: --apply validates every card first.
    validate_queries(api, dbid, catalog, full=args.verify_all or args.apply)
    if args.verify or args.verify_all:
        print('✓ Chỉ kiểm tra, CHƯA thay đổi dashboard.')
        return
    if not args.apply:
        print('✓ Dữ liệu hợp lệ, chưa cập nhật. Dùng --apply để triển khai.')
        return
    cid = ensure_collection(api)
    ids = upsert_questions(api, cid, dbid, catalog)
    upsert_dashboard(api, cid, catalog, ids, args.weather_year)


if __name__ == '__main__':
    try:
        main()
    except (AssertionError, RuntimeError, ValueError, KeyError) as exc:
        print('LỖI: %s' % exc, file=sys.stderr)
        sys.exit(1)
