"""Hand-made raw Centreline files that mirror the City's published layouts."""

import csv
import json
from pathlib import Path

DOWNLOAD_DATE = "2026-11-20"

SEGMENTS_HEADER = (
    "_id,CENTRELINE_ID,LINEAR_NAME_ID,LINEAR_NAME_FULL,LINEAR_NAME_FULL_LEGAL,"
    "ADDRESS_L,ADDRESS_R,PARITY_L,PARITY_R,LO_NUM_L,HI_NUM_L,LO_NUM_R,HI_NUM_R,"
    "BEGIN_ADDR_POINT_ID_L,END_ADDR_POINT_ID_L,BEGIN_ADDR_POINT_ID_R,"
    "END_ADDR_POINT_ID_R,BEGIN_ADDR_L,END_ADDR_L,BEGIN_ADDR_R,END_ADDR_R,"
    "LOW_NUM_ODD,HIGH_NUM_ODD,LOW_NUM_EVEN,HIGH_NUM_EVEN,LINEAR_NAME,"
    "LINEAR_NAME_TYPE,LINEAR_NAME_DIR,LINEAR_NAME_DESC,LINEAR_NAME_LABEL,"
    "FROM_INTERSECTION_ID,TO_INTERSECTION_ID,ONEWAY_DIR_CODE,ONEWAY_DIR_CODE_DESC,"
    "FEATURE_CODE,FEATURE_CODE_DESC,JURISDICTION,CENTRELINE_STATUS,OBJECTID,"
    "MI_PRINX,geometry"
).split(",")

INTERSECTIONS_HEADER = (
    "_id,INTERSECTION_ID,DATE_EFFECTIVE,DATE_EXPIRY,ELEVATION_ID,"
    "INTERSECTION_DESC,CLASSIFICATION,CLASSIFICATION_DESC,NUMBER_OF_ELEVATIONS,"
    "ELEVATION_FEATURE_CODE,ELEVATION_FEATURE_CODE_DESC,ELEVATION_LEVEL,ELEVATION,"
    "ELEVATION_UNIT,HEIGHT_RESTRICTION,HEIGHT_RESTRICTION_UNIT,STATE,"
    "TRANS_ID_CREATE,TRANS_ID_EXPIRE,OBJECTID,geometry"
).split(",")


def segment_row(
    segment_id: str,
    name: str,
    from_id: str,
    to_id: str,
    oneway: str,
    oneway_desc: str,
    feature_code: str,
    feature_desc: str,
    coordinates: list[list[float]],
) -> dict[str, str]:
    row = {column: "" for column in SEGMENTS_HEADER}
    row.update(
        {
            "_id": segment_id,
            "CENTRELINE_ID": segment_id,
            "LINEAR_NAME_FULL": name,
            "ADDRESS_L": "None",
            "FROM_INTERSECTION_ID": from_id,
            "TO_INTERSECTION_ID": to_id,
            "ONEWAY_DIR_CODE": oneway,
            "ONEWAY_DIR_CODE_DESC": oneway_desc,
            "FEATURE_CODE": feature_code,
            "FEATURE_CODE_DESC": feature_desc,
            "JURISDICTION": "CITY OF TORONTO",
            "CENTRELINE_STATUS": "None",
            "geometry": json.dumps(
                {"coordinates": [coordinates], "type": "MultiLineString"}
            ),
        }
    )
    return row


def intersection_row(
    intersection_id: str,
    elevation_id: str,
    name: str,
    classification: str,
    classification_desc: str,
    elevations: str,
    level: str,
    lon: float,
    lat: float,
) -> dict[str, str]:
    row = {column: "" for column in INTERSECTIONS_HEADER}
    row.update(
        {
            "_id": elevation_id,
            "INTERSECTION_ID": intersection_id,
            "DATE_EFFECTIVE": "2024-07-03T11:33:28",
            "DATE_EXPIRY": "2999-12-31T19:00:00",
            "ELEVATION_ID": elevation_id,
            "INTERSECTION_DESC": name,
            "CLASSIFICATION": classification,
            "CLASSIFICATION_DESC": classification_desc,
            "NUMBER_OF_ELEVATIONS": elevations,
            "ELEVATION_LEVEL": level,
            "ELEVATION_UNIT": "None",
            "geometry": json.dumps({"coordinates": [[lon, lat]], "type": "MultiPoint"}),
        }
    )
    return row


FIXTURE_SEGMENTS = [
    segment_row(
        "1001",
        "Jarvis St",
        "100",
        "200",
        "1",
        "One-Way (Follow Digitization)",
        "201200",
        "Major Arterial",
        [[-79.37, 43.65], [-79.35, 43.69]],
    ),
    segment_row(
        "1002",
        "Waterfront Trl",
        "200",
        "300",
        "",
        "Not One-Way",
        "204001",
        "Trail",
        [[-79.35, 43.69], [-79.50, 43.75]],
    ),
]

FIXTURE_INTERSECTIONS = [
    # Inside the fixture Study Area.
    intersection_row(
        "100",
        "101",
        "Jarvis St / Front St E",
        "MJRSL",
        "Major-Single Level",
        "1",
        "",
        -79.37,
        43.65,
    ),
    # Inside; a two-level intersection published as one row per elevation.
    intersection_row(
        "200",
        "202",
        "Bayview Ave / Pottery Rd",
        "MNRML",
        "Minor-Multi Level",
        "2",
        "1",
        -79.35,
        43.69,
    ),
    intersection_row(
        "200",
        "201",
        "Bayview Ave / Pottery Rd",
        "MNRML",
        "Minor-Multi Level",
        "2",
        "0",
        -79.35,
        43.69,
    ),
    # Outside.
    intersection_row(
        "300",
        "301",
        "Steeles Ave W / Keele St",
        "MJRSL",
        "Major-Single Level",
        "1",
        "",
        -79.50,
        43.75,
    ),
]


def write_csv(
    raw_dir: Path,
    package: str,
    filename: str,
    header: list[str],
    rows: list[dict[str, str]],
) -> Path:
    folder = raw_dir / package / DOWNLOAD_DATE
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / filename
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return path


def write_centreline(
    raw_dir: Path,
    segments: list[dict[str, str]] = FIXTURE_SEGMENTS,
    intersections: list[dict[str, str]] = FIXTURE_INTERSECTIONS,
    segments_header: list[str] = SEGMENTS_HEADER,
    intersections_header: list[str] = INTERSECTIONS_HEADER,
) -> None:
    """Write both Centreline raw files under their CKAN package folders."""
    write_csv(
        raw_dir,
        "toronto-centreline-tcl",
        "centreline_4326.csv",
        segments_header,
        segments,
    )
    write_csv(
        raw_dir,
        "intersection-file-city-of-toronto",
        "centreline_intersection_4326.csv",
        intersections_header,
        intersections,
    )
