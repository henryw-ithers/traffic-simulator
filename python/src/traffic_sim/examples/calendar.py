"""Calendar features (issue #35, group 7 of #25): ``is_peak``,
``pandemic_period``, ``is_holiday`` and ``is_school_day``.

``calendar_tables`` creates the temp tables ``holidays`` (Ontario's public
holidays, observed days included) and ``school_closed`` (days TDSB schools
were closed outside their breaks); ``school_cte`` is the ``school`` CTE, one
row per count date in ``usable``.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta
from pathlib import Path

import duckdb

from traffic_sim.pipeline import REFERENCE_DIR
from traffic_sim.staging import sql_string

SCHOOL_CALENDAR_FILE = REFERENCE_DIR / "school_calendar.csv"
SCHOOL_CLOSURES_FILE = REFERENCE_DIR / "school_closures.csv"  # COVID-19, cited
"""TDSB school years: first and last day, winter break and March break, one
sourced row a school year (issue #35)."""

PEAK = "isodow(h.count_date) <= 5 AND hour(h.hour_start) IN (7, 8, 9, 16, 17, 18)"
"""``is_peak``: a weekday hour starting 07:00 to 09:00 (AM peak) or 16:00 to
18:00 (PM peak)."""

# Ontario declared a provincial COVID-19 emergency on 2020-03-17 (Order in
# Council 518/2020, https://www.ontario.ca/orders-in-council/oc-5182020).
PANDEMIC_START = date(2020, 3, 17)
# Henry, 2026-12-07: traffic recovered only after 2022 (matched repeat counts
# were 0.82 to 0.91 of 2017-19 levels from 2020 to 2023). The column and the
# Model Config's default pandemic_end (model_config) both end here (#28; the
# column ended 2021-12-31 in part 1).
PANDEMIC_END = date(2022, 12, 31)
PANDEMIC = f"h.count_date BETWEEN DATE '{PANDEMIC_START}' AND DATE '{PANDEMIC_END}'"
"""``pandemic_period``: counted while COVID-19 made traffic abnormal."""


def easter(year: int) -> date:
    """Easter Sunday: the anonymous Gregorian algorithm (Meeus, 1991)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    g = (b - (b + 8) // 25 + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = h + m - 7 * ((a + 11 * h + 22 * m) // 451) + 114
    return date(year, n // 31, n % 31 + 1)


def nth_monday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(7 - first.weekday()) % 7 + 7 * (n - 1))


def monday_holidays(year: int) -> set[date]:
    """Ontario's public holidays that move with the calendar, plus Good Friday.

    Schools close on all of them that fall in the school year.
    """
    may_25 = date(year, 5, 25)
    days = {
        easter(year) - timedelta(days=2),  # Good Friday
        may_25 - timedelta(days=may_25.weekday() or 7),  # Victoria Day
        nth_monday(year, 9, 1),  # Labour Day
        nth_monday(year, 10, 2),  # Thanksgiving
    }
    if year >= 2008:
        days.add(nth_monday(year, 2, 3))  # Family Day, first held 2008-02-18
    return days


def ontario_holidays(year: int) -> set[date]:
    """Ontario's public holidays under the Employment Standards Act, 2000.

    https://www.ontario.ca/document/your-guide-employment-standards-act-0/public-holidays
    The Civic Holiday (August) and Easter Monday aren't public holidays. A
    fixed-date holiday on a weekend is also observed on the next weekday that
    isn't itself a holiday (Christmas on Saturday: Monday; Boxing Day on
    Sunday: Tuesday), as the Ontario Public Service and most employers do.
    """
    fixed = [date(year, 1, 1), date(year, 7, 1), date(year, 12, 25), date(year, 12, 26)]
    days = monday_holidays(year) | set(fixed)
    for day in (d for d in fixed if d.weekday() >= 5):
        observed = day
        while observed.weekday() >= 5 or observed in days:
            observed += timedelta(days=1)
        days.add(observed)
    return days


def calendar_tables(con: duckdb.DuckDBPyConnection, years: Iterable[int]) -> None:
    """Create the temp tables ``holidays`` and ``school_closed`` on ``con``
    for ``years``, the years counted."""
    years = list(years)
    holidays = sorted(day for year in years for day in ontario_holidays(year))
    # Schools also close on Easter Monday; New Year's, Christmas and Boxing
    # Day fall in the winter break, and observed days don't close them
    # (TDSB resumed on 2011-01-03).
    closed = [
        day
        for year in years
        for day in monday_holidays(year) | {easter(year) + timedelta(days=1)}
    ]
    for name, days in [("holidays", holidays), ("school_closed", closed)]:
        con.execute(
            f"CREATE TEMP TABLE {name} AS SELECT unnest($1::DATE[]) AS day", [days]
        )
    # Spells when schools were closed to in-person classes.
    con.execute(f"""
        INSERT INTO school_closed
        SELECT unnest(generate_series(first_day, last_day, INTERVAL 1 DAY))::DATE
        FROM read_csv({sql_string(SCHOOL_CLOSURES_FILE)}, header = true)
        """)


def school_cte(school_calendar: Path) -> str:
    """The ``school`` CTE: ``is_school_day`` per count date in ``usable``,
    from the school years in ``school_calendar``."""
    calendar = sql_string(school_calendar)
    return f"""-- A school year runs from September 1 to August 31; dates
                -- outside every school year on file stay unknown.
                school AS (
                    SELECT d.count_date,
                        isodow(d.count_date) <= 5
                        AND d.count_date BETWEEN c.first_day AND c.last_day
                        AND d.count_date NOT BETWEEN c.winter_break_start
                            AND c.winter_break_end
                        AND d.count_date NOT BETWEEN c.march_break_start
                            AND c.march_break_end
                        AND d.count_date NOT IN (SELECT day FROM school_closed)
                            AS is_school_day
                    FROM (SELECT DISTINCT count_date FROM usable) AS d
                    JOIN read_csv({calendar}, header = true) AS c
                        ON d.count_date BETWEEN make_date(year(c.first_day), 9, 1)
                            AND make_date(year(c.last_day), 8, 31)
                )"""
