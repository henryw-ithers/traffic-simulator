"""Hand-made ECCC climate downloads, laid out as ``fetch`` saves them (#48)."""

import csv
from pathlib import Path

DOWNLOAD_DATE = "2026-12-14"

CLIMATE_CSV = b'\xef\xbb\xbf"Longitude (x)","Latitude (y)"\n'
"""What fake HTTP functions answer the climate site with: a header line."""

HOURLY_COLUMNS = [
    "Longitude (x)", "Latitude (y)", "Station Name", "Climate ID", "Date/Time (LST)",
    "Year", "Month", "Day", "Time (LST)", "Flag", "Temp (°C)", "Temp Flag",
    "Dew Point Temp (°C)", "Dew Point Temp Flag", "Rel Hum (%)", "Rel Hum Flag",
    "Precip. Amount (mm)", "Precip. Amount Flag", "Wind Dir (10s deg)",
    "Wind Dir Flag", "Wind Spd (km/h)", "Wind Spd Flag", "Visibility (km)",
    "Visibility Flag", "Stn Press (kPa)", "Stn Press Flag", "Hmdx", "Hmdx Flag",
    "Wind Chill", "Wind Chill Flag", "Weather",
]  # fmt: skip
DAILY_COLUMNS = [
    "Longitude (x)", "Latitude (y)", "Station Name", "Climate ID", "Date/Time",
    "Year", "Month", "Day", "Data Quality", "Max Temp (°C)", "Max Temp Flag",
    "Min Temp (°C)", "Min Temp Flag", "Mean Temp (°C)", "Mean Temp Flag",
    "Heat Deg Days (°C)", "Heat Deg Days Flag", "Cool Deg Days (°C)",
    "Cool Deg Days Flag", "Total Rain (mm)", "Total Rain Flag", "Total Snow (cm)",
    "Total Snow Flag", "Total Precip (mm)", "Total Precip Flag",
    "Snow on Grnd (cm)", "Snow on Grnd Flag", "Dir of Max Gust (10s deg)",
    "Dir of Max Gust Flag", "Spd of Max Gust (km/h)", "Spd of Max Gust Flag",
]  # fmt: skip

# An hour is (station ID, "YYYY-MM-DD HH:00" in standard time, temperature,
# precipitation amount, weather description); "" is blank, as published. An
# hour whose temperature is None has no observations: the site writes it as a
# short row of its first nine fields.
Hour = tuple[int, str, str | None, str, str]
# A day is (station ID, "YYYY-MM-DD", snow on the ground in cm, the day's other
# observations by column). With none, the station recorded nothing else.
Day = tuple[int, str, str, dict[str, str]]


def write_csv(path: Path, columns: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # The site writes a byte-order mark and quotes every field.
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle, quoting=csv.QUOTE_ALL)
        writer.writerow(columns)
        for row in rows:
            values = [row.get(c, "") for c in columns]
            writer.writerow(values[:9] if row.get("short") else values)


def write_climate(
    raw_dir: Path, hours: list[Hour], days: list[Day] = (), day: str = DOWNLOAD_DATE
) -> None:
    """One hourly file per station-month and one daily file per station-year."""
    files: dict[Path, list[dict[str, str]]] = {}
    for station, stamp, temp, precip, weather in hours:
        year, month = stamp[:4], stamp[5:7]
        path = (
            raw_dir
            / "eccc-climate-hourly"
            / day
            / (f"hourly_{station}_{year}_{month}.csv")
        )
        files.setdefault(path, []).append({
            "Station Name": f"STATION {station}", "Date/Time (LST)": stamp,
            "Year": year, "Month": month, "Day": stamp[8:10],
            "Time (LST)": stamp[11:], "Temp (°C)": temp,
            "Precip. Amount (mm)": precip, "Weather": weather or "NA",
            "short": temp is None,
        })  # fmt: skip
    for path, rows in files.items():
        write_csv(path, HOURLY_COLUMNS, rows)
    daily: dict[Path, list[dict[str, str]]] = {}
    for station, stamp, snow, observed in days:
        path = raw_dir / "eccc-climate-daily" / day / f"daily_{station}_{stamp[:4]}.csv"
        daily.setdefault(path, []).append({
            "Station Name": f"STATION {station}", "Date/Time": stamp,
            "Year": stamp[:4], "Month": stamp[5:7], "Day": stamp[8:10],
            "Snow on Grnd (cm)": snow, **observed,
        })  # fmt: skip
    for path, rows in daily.items():
        write_csv(path, DAILY_COLUMNS, rows)
