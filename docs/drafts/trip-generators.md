# Trip generators: draft impact list (third draft)

**Status:** DRAFT 3 for Henry's review (2026-12-07). Draft 3 adds a parking-supply estimate as a second, independent measure (see [Parking supply](#parking-supply-second-measure-draft-3)). It does not change `impact_score`. Draft 2 notes follow. Not used by any code yet. Feeds the trip-generator feature idea in issue #23. Draft 2 applies Henry's 2026-12-07 feedback: a 0–10 score anchored on Yorkdale replaces the tiers, there is a Toronto car-share adjustment by ward, universities get a student car-share cap and residence exclusion, and commuter-lot stations get a lot-based estimate. Hospital cluster totals were tried and then dropped at Henry's request: each hospital keeps its own row and score.
**File:** [`python/src/traffic_sim/reference/trip_generators.csv`](../../python/src/traffic_sim/reference/trip_generators.csv), 330 rows, 259 scored.
**Build:** [`python/scripts/build_trip_generators.py`](../../python/scripts/build_trip_generators.py).

**In the repo (issue #42, 2026-12-14):** the CSV (now 423 rows, 352 scored) and this document came over from the `trip-generators` branch; nothing else did. The CSV now feeds the trip-generator feature group (`traffic_sim/examples/trip_generators.py`; columns in [data-sources.md](../data-sources.md#trip-generators)). The build script linked below stays on that branch (commit 291c3e2) and is not in main.

## Opening-date check pass (issue #42, 2026-12-14)

A blank `opened` means "open since before 1984", the year of the first count (spec #40, story 13). This pass looked up an opening date for every place with a blank `opened` and an `impact_score` of 1 or more, so that a place opened after 1984 doesn't count for counts before it existed (story 14). There are 31 such places. All 31 opened before 1984, so **no date was added and the CSV is unchanged**. Sources are public pages only (Wikipedia); no Google data was used. All accessed 2026-12-14.

| Place | Score | Opened | Source |
|---|---|---|---|
| Yorkdale Shopping Centre | 10.00 | 1964 | [List of shopping malls in Toronto](https://en.wikipedia.org/wiki/List_of_shopping_malls_in_Toronto) |
| Scarborough Town Centre | 9.84 | 1973 | [List of shopping malls in Toronto](https://en.wikipedia.org/wiki/List_of_shopping_malls_in_Toronto) |
| Sherway Gardens | 9.70 | 1971 | [List of shopping malls in Toronto](https://en.wikipedia.org/wiki/List_of_shopping_malls_in_Toronto) |
| Fairview Mall | 7.93 | 1970 | [List of shopping malls in Toronto](https://en.wikipedia.org/wiki/List_of_shopping_malls_in_Toronto) |
| Cloverdale Mall | 6.26 | 1956-11-15 | [Cloverdale Mall](https://en.wikipedia.org/wiki/Cloverdale_Mall) |
| Sunnybrook Health Sciences Centre (Bayview campus) | 5.80 | 1948 (first patient 1946) | [Sunnybrook Health Sciences Centre](https://en.wikipedia.org/wiki/Sunnybrook_Health_Sciences_Centre) |
| Cedarbrae Mall | 5.78 | 1962 | [Cedarbrae Mall](https://en.wikipedia.org/wiki/Cedarbrae_Mall) |
| Centerpoint Mall | 5.68 | 1966-06-01 | [Centerpoint Mall (Toronto)](https://en.wikipedia.org/wiki/Centerpoint_Mall_(Toronto)) |
| Bayview Village Shopping Centre | 5.62 | 1963 | [Bayview Village Shopping Centre](https://en.wikipedia.org/wiki/Bayview_Village_Shopping_Centre) |
| Bridlewood Mall | 5.27 | 1975 | [Bridlewood Mall](https://en.wikipedia.org/wiki/Bridlewood_Mall) |
| Agincourt Mall | 4.84 | 1966 (October or November; the page gives both) | [Agincourt Mall](https://en.wikipedia.org/wiki/Agincourt_Mall) |
| East York Town Centre | 4.59 | 1960, as Thorncliffe Market Place | [East York Town Centre](https://en.wikipedia.org/wiki/East_York_Town_Centre) |
| Parkway Mall | 4.55 | 1958 | [Parkway Mall](https://en.wikipedia.org/wiki/Parkway_Mall) |
| Woodside Square | 4.49 | 1977 | [Woodside Square](https://en.wikipedia.org/wiki/Woodside_Square) |
| Eglinton Square | 4.12 | 1953, as a strip plaza | [Eglinton Square](https://en.wikipedia.org/wiki/Eglinton_Square) |
| Toronto Eaton Centre | 3.90 | 1977 | [List of shopping malls in Toronto](https://en.wikipedia.org/wiki/List_of_shopping_malls_in_Toronto) |
| Dufferin Mall | 3.29 | 1973 as a mall (a plaza since 1957) | [Dufferin Mall](https://en.wikipedia.org/wiki/Dufferin_Mall) |
| North York General Hospital (General site) | 2.82 | 1968 | [North York General Hospital](https://en.wikipedia.org/wiki/North_York_General_Hospital) |
| Union station (Line 1) | 2.43 | 1954-03-30 | [Union station (TTC)](https://en.wikipedia.org/wiki/Union_station_(TTC)) |
| Galleria Shopping Centre | 2.08 | 1972 | [Galleria Shopping Centre (Toronto)](https://en.wikipedia.org/wiki/Galleria_Shopping_Centre_(Toronto)) |
| Yonge station (Line 2) | 1.88 | 1966-02-26 | [Bloor–Yonge station](https://en.wikipedia.org/wiki/Bloor%E2%80%93Yonge_station) |
| Michael Garron Hospital | 1.83 | 1929, as Toronto East General | [Michael Garron Hospital](https://en.wikipedia.org/wiki/Michael_Garron_Hospital) |
| Finch station (Line 1) | 1.81 | 1974-03-29 | [Finch station](https://en.wikipedia.org/wiki/Finch_station) |
| Kipling station (Line 2) | 1.78 | 1980-11-21 | [Kipling station](https://en.wikipedia.org/wiki/Kipling_station) |
| Bloor station (Line 1) | 1.75 | 1954-03-30 | [Bloor–Yonge station](https://en.wikipedia.org/wiki/Bloor%E2%80%93Yonge_station) |
| Etobicoke General Hospital (William Osler) | 1.69 | 1972 | [Etobicoke General Hospital](https://en.wikipedia.org/wiki/Etobicoke_General_Hospital) |
| Scarborough Health Network - Centenary site | 1.44 | 1967-07-01 | [Centenary Hospital](https://en.wikipedia.org/wiki/Centenary_Hospital) |
| St George station (Line 1) | 1.35 | 1963-02-28 | [St. George station](https://en.wikipedia.org/wiki/St._George_station) |
| St George station (Line 2) | 1.29 | 1966-02-26 | [St. George station](https://en.wikipedia.org/wiki/St._George_station) |
| OCAD University | 1.09 | 1921, at its McCaul Street site | [OCAD University](https://en.wikipedia.org/wiki/OCAD_University) |
| TMU station (Line 1) | 1.01 | 1954-03-30, as Dundas | [TMU station](https://en.wikipedia.org/wiki/TMU_station) |

Notes from the pass, for Henry (nothing changed):
- **Places grew after opening.** Some sites expanded after 1984 (Etobicoke General's new tower opened June 2019; Bridlewood was redeveloped 1998 to 1999). The feature uses today's score for every date, so it can't see growth, only opening and closing.
- **The Galleria's `closed` is "2020" (indoor mall only).** Wikipedia gives no exact day; demolition began in January 2020. Read as a year, the feature stops counting it from 2020-01-01.
- **Year-only and year-month dates** already in the CSV (Woodbine 1985, Lawrence Allen 1989, Shops at Don Mills 2009, Stock Yards Village 2014-03, Hennick Humber 2015, Varsity 2007) count only while certainly open: from the first day after that year or month. See [data-sources.md](../data-sources.md#trip-generators).

## Decision: score basis (Henry, 2026-12-07)

After seeing the draft-3 parking comparison, Henry decided:
- **Universities** are scored on the parking-based estimate (`parking_trips_estimate`) wherever a sourced space count exists. Otherwise they keep the current estimate.
- **Malls and hospitals** keep the current estimate. Yorkdale is the anchor (score 10) and stays on its current 45,270.

`score_basis` (current or parking) records which estimate each row's `impact_score` uses. `est_daily_vehicle_trips` still holds the current-method estimate for every row.

Seven rows use parking: the three York Keele thirds (2.27 each) and the four U of T St. George quarters (0.49 each). TMU (9.50) and UTSC (6.96) have no sourced space count, so they stay on the current estimate. All other rows are unchanged.

## Decision: university rows are parking facilities (Henry, 2026-12-07)

For U of T St. George, York Keele, UTSC and TMU, the point of interest is now each parking garage or lot, not the campus. The 9 campus, quarter and third rows are replaced by 20 facility rows.

Each facility row:
- sits at the facility's location: the point or polygon centroid. No entrance locations were found.
- is scored on its own spaces: 10 × (spaces × turnover 2 × 2) / Yorkdale's 45,270.
- has a `campus` column, so rows can be grouped by campus.
- has `size_measure = parking_spaces` and a blank `est_daily_vehicle_trips`, because the current campus method doesn't apply to a single facility.

A campus total is split only where per-facility counts exist. Otherwise it stays as one row at a main garage.

| Campus | Rows | How the total is split |
|---|---|---|
| UTSC | 10 | per lot, as in the table below. The 13 small unnamed bays are combined into one row at their area-weighted centroid. |
| TMU | 5 | one per facility, from the accessible-space method |
| York Keele | 4 | OSM `capacity` tags give three lots: Founders Road East 692, Founders Road West 533, Founders Road East Visitors 197. The other 6,278 of York's 7,700 stay in one row at the York Lanes garage. |
| U of T St. George | 1 | only the Landmark Garage has its own count (237), so all 2,198 stay in one row there |

Notes on the main-garage rows:
- **York Lanes** was chosen because no size is published for any of York's three garages (Arboretum, Student Services, York Lanes), and York Lanes is the central one. That choice is mine.
- **York's 7,700 also covers Glendon's lots.** They can't be separated, so the York Lanes row includes them and the Glendon row keeps its current estimate.

Glendon and OCAD have no sourced parking, so both keep their campus rows on the current estimate.

**Effect.** The York Lanes row (6,278 spaces) scores 5.55, rank 14, because a whole campus's unsplit parking sits at one point. St. George's single row scores 1.94. Each UTSC and TMU facility now scores below 1.

## Decision: St. George from U of T's own facility list (Henry, 2026-12-08)

This replaces the 38 OSM-based St. George rows from the 2026-12-07 area split. There is now one row per facility on U of T Transportation Services' [parking list](https://transportation.utoronto.ca/parking-map-rates/), placed at its address.

**How each facility is sized:**
- **Landmark Garage** keeps its published 237 spaces, 7 of them accessible ([U of T](https://transportation.utoronto.ca/park-and-power-up-beneath-the-circle)).
- **Eight facilities** with an accessible-space count on U of T's [accessible parking page](https://transportation.utoronto.ca/accessible-parking/) are sized from O. Reg. 191/11 bands, as for TMU. The middle of each band is used:

  | Accessible spaces | Total spaces in band | Used |
  |---|---|---|
  | 1 | 1–25 | 13 |
  | 2 | 26–50 | 38 |
  | 3 | 51–75 | 63 |
  | 6 | 134–166 | 150 |
  | 7 | 167–250 | 208.5 |

  Landmark's 7 accessible spaces fall in the 167–250 band, which agrees with its published 237. These sizes sum to 798.5, under 2,198, so nothing had to be scaled down.
- **The 17 facilities with no size information** share the remaining 1,162.5 spaces equally, about 68 each.

**Left out:**
- 162 St. George St, which U of T lists as under construction and unavailable.
- "Tower Road" (2 accessible spaces), which is on the accessible page but not on the facility list.

**Total.** Per-row rounding brings the campus sum to 2,191 rather than 2,198.

**Locations:** points come from Nominatim (OSM, ODbL) at the address. Some are less precise:
- **Street centroid only:** 71 Prince Arthur, 2 Bedford, 17 Glen Morris and 42 Harbord. Nominatim had no house number for these.
- **Rotman:** placed at the Rotman building (105 St. George), because U of T gives the garage entrance as 97 St. George but that address didn't geocode.
- **CAMH (33 Ursula Franklin):** U of T says its entrance is off Spadina Rd, but no point is published, so the address is used.

| Facility | Accessible spaces | Size basis | Spaces | Score | Rank | Point |

|---|---|---|---|---|---|---|

| 35 Hart House Circle, Landmark Garage (Lot R) | 7 | own count | 237 | 0.21 | 173 | Nominatim (address) |

| 97-107 St. George St, Rotman garage (Lot P; entrance at 97) | 7 | accessible spaces | 208 | 0.18 | 186 | Nominatim (Rotman building, 105 St. George) |

| 213 Huron St, Bahen Centre (Lot C) | 6 | accessible spaces | 150 | 0.13 | 212 | Nominatim (address) |

| 71 Prince Arthur Ave, OISE (Lot I) | 6 | accessible spaces | 150 | 0.13 | 213 | Nominatim (street) |

| 89 Chestnut St, Chestnut Residence garage | 6 | accessible spaces | 150 | 0.13 | 214 | Nominatim (address) |

| 124 Edward St, Faculty of Dentistry | — | equal share | 68 | 0.06 | 258 | Nominatim (address) |

| 155 College St | — | equal share | 68 | 0.06 | 259 | Nominatim (address) |

| 170 College St | — | equal share | 68 | 0.06 | 260 | Nominatim (address) |

| 2 Bedford Rd, OISE (Lot M) | — | equal share | 68 | 0.06 | 261 | Nominatim (street) |

| 200 College St | — | equal share | 68 | 0.06 | 262 | Nominatim (address) |

| 223 College St | — | equal share | 68 | 0.06 | 263 | Nominatim (address) |

| 229 College St | — | equal share | 68 | 0.06 | 264 | Nominatim (address) |

| 33 Ursula Franklin St (CAMH; entrance off Spadina Rd) | — | equal share | 68 | 0.06 | 265 | Nominatim (address) |

| 40 Sussex Ave | — | equal share | 68 | 0.06 | 266 | Nominatim (address) |

| 42 Harbord St | — | equal share | 68 | 0.06 | 267 | Nominatim (street) |

| 6 King's College Rd, Pratt Building (Lot O) | — | equal share | 68 | 0.06 | 268 | Nominatim (address) |

| 60 St. George St, Physics (Lot B) | — | equal share | 68 | 0.06 | 269 | Nominatim (address) |

| 63 St. George St, Knox College (Lot K) | — | equal share | 68 | 0.06 | 270 | Nominatim (address) |

| 730 Yonge St | — | equal share | 68 | 0.06 | 271 | Nominatim (address) |

| 78 Queen's Park Cres, Faculty of Law | — | equal share | 68 | 0.06 | 272 | Nominatim (Jackman Law Building) |

| 88 College St | — | equal share | 68 | 0.06 | 273 | Nominatim (address) |

| 90 Wellesley St W | — | equal share | 68 | 0.06 | 274 | Nominatim (address) |

| 371 Bloor St W | 3 | accessible spaces | 63 | 0.06 | 279 | Nominatim (address) |

| 17 Glen Morris St, Grad House (Lot N) | 2 | accessible spaces | 38 | 0.03 | 301 | Nominatim (street) |

| 19 Ursula Franklin St, Anthropology | 1 | accessible spaces | 13 | 0.01 | 330 | Nominatim (address) |

| 256 McCaul St | 1 | accessible spaces | 13 | 0.01 | 331 | Nominatim (address) |

| 55 St. George St, Myhal Centre garage (Lot A) | 1 | accessible spaces | 13 | 0.01 | 332 | Nominatim (address) |

## Decision: York Keele split by area; Glendon scored on parking (Henry, 2026-12-07 and 2026-12-08)

**York Keele (2026-12-07).** York's published 7,700 spaces are spread across its OSM lots and garages, in proportion to floor area. Floor area is footprint × `building:levels` where tagged, otherwise footprint. Each facility is one row at its polygon centroid, with `score_basis = parking_split_by_area`.

The arithmetic: 7,700, minus Glendon's 493 (taken from area), minus the three Founders Road lots with their own OSM `capacity` (1,422), leaves 5,785 to split.

These get no share:
- on-street parking (`street_side`, `lane`)
- `access=no`
- garages mapped only as a point

The OSM extract was fetched 2026-12-07 and is cached as `data/raw/trip-generators/university-parking-osm.json`. The outline is York Keele way 15396822.

**Sobeys Stadium lots (2026-12-08).** The two unnamed lots beside Sobeys Stadium (OSM ways 8071388 and 870603184) are dropped, and the remainder is re-split. Henry accepted this as a default.

**Glendon (2026-12-08).** Glendon's campus row is replaced by its 8 OSM lots, each scored on area ÷ 31.6 m², 493 spaces in total. Henry accepted this as a default.

**Please check:**
- **Arboretum and Student Services garages** have no `building:levels` in OSM, so they count only their footprint.
- **The St. George equal shares** are a placeholder. They put about 68 spaces on every unsized facility, whether it's a large garage or a small lot.

#### York Keele

| Facility | Footprint (m²) | Levels | Floor area (m²) | Spaces | Score | Rank | Basis |
|---|---|---|---|---|---|---|---|
| Shoreham Drive Lot (OSM way 839946676) | 21,699 | 1 (not tagged) | 21,699 | 860 | 0.76 | 43 | split by area |
| York Boulevard Lot (OSM way 14804446) | 20,312 | 1 (not tagged) | 20,312 | 805 | 0.71 | 46 | split by area |
| Founders Road East Lot (OSM way 1212843595) | 21,676 | 1 (not tagged) | 21,676 | 692 | 0.61 | 52 | own count (OSM capacity) |
| Founders Road West Lot (OSM way 14804688) | 17,605 | 1 (not tagged) | 17,605 | 533 | 0.47 | 67 | own count (OSM capacity) |
| unnamed lot (OSM way 794898177) | 10,603 | 1 (not tagged) | 10,603 | 420 | 0.37 | 88 | split by area |
| Albany Road Lot (OSM way 1212843594) | 9,515 | 1 (not tagged) | 9,515 | 377 | 0.33 | 106 | split by area |
| unnamed lot (OSM way 157967630) | 7,870 | 1 (not tagged) | 7,870 | 312 | 0.28 | 137 | split by area |
| York Lanes Parking Garage (OSM way 125101553) | 3,532 | 2 | 7,064 | 280 | 0.25 | 152 | split by area |
| Northwest Gate North Lot (OSM way 687743203) | 5,979 | 1 (not tagged) | 5,979 | 237 | 0.21 | 174 | split by area |
| Founders Road East Visitors Lot (OSM way 1212843596) | 6,380 | 1 (not tagged) | 6,380 | 197 | 0.17 | 191 | own count (OSM capacity) |
| Haynes Avenue Lot (OSM way 839208325) | 4,676 | 1 (not tagged) | 4,676 | 185 | 0.16 | 198 | split by area |
| Northwest Gate South Lot (OSM way 687743214) | 4,171 | 1 (not tagged) | 4,171 | 165 | 0.15 | 203 | split by area |
| Northwest Gate Lot (OSM way 687743210) | 4,071 | 1 (not tagged) | 4,071 | 161 | 0.14 | 206 | split by area |
| Chimneystack Lot (OSM way 181332466) | 3,938 | 1 (not tagged) | 3,938 | 156 | 0.14 | 209 | split by area |
| Vanier Lot (OSM way 183248353) | 3,892 | 1 (not tagged) | 3,892 | 154 | 0.14 | 210 | split by area |
| Passy Crescent Lot (OSM way 179214438) | 3,458 | 1 (not tagged) | 3,458 | 137 | 0.12 | 224 | split by area |
| Arboretum Parking Garage (OSM way 8071395) | 3,247 | 1 (not tagged) | 3,247 | 129 | 0.11 | 228 | split by area |
| The Pond Road Lot (OSM way 839208326) | 3,189 | 1 (not tagged) | 3,189 | 126 | 0.11 | 229 | split by area |
| Nelson Road Lot (OSM way 839208340) | 2,650 | 1 (not tagged) | 2,650 | 105 | 0.09 | 231 | split by area |
| unnamed lot (OSM way 181332623) | 2,678 | 1 (not tagged) | 2,678 | 106 | 0.09 | 232 | split by area |
| Atkinson Lot (OSM way 1212777661) | 2,429 | 1 (not tagged) | 2,429 | 96 | 0.09 | 240 | split by area |
| unnamed lot (OSM way 181332610) | 2,128 | 1 (not tagged) | 2,128 | 84 | 0.08 | 249 | split by area |
| Thompson Road Lot (OSM way 33074982) | 1,894 | 1 (not tagged) | 1,894 | 75 | 0.07 | 256 | split by area |
| unnamed lot (OSM way 181332621) | 1,685 | 1 (not tagged) | 1,685 | 67 | 0.06 | 275 | split by area |
| Lumbers Lot (OSM way 33075427) | 1,535 | 1 (not tagged) | 1,535 | 61 | 0.05 | 280 | split by area |
| Thompson Road East Lot (OSM way 845096352) | 1,420 | 1 (not tagged) | 1,420 | 56 | 0.05 | 282 | split by area |
| unnamed lot (OSM way 879057046) | 1,337 | 1 (not tagged) | 1,337 | 53 | 0.05 | 285 | split by area |
| unnamed lot (OSM way 181332618) | 1,176 | 1 (not tagged) | 1,176 | 47 | 0.04 | 289 | split by area |
| unnamed lot (OSM way 181332615) | 985 | 1 (not tagged) | 985 | 39 | 0.04 | 296 | split by area |
| unnamed lot (OSM way 181332614) | 937 | 1 (not tagged) | 937 | 37 | 0.03 | 302 | split by area |
| unnamed lot (OSM way 879087643) | 940 | 1 (not tagged) | 940 | 37 | 0.03 | 303 | split by area |
| unnamed lot (OSM way 333459988) | 860 | 1 (not tagged) | 860 | 34 | 0.03 | 304 | split by area |
| unnamed lot (OSM way 879919430) | 892 | 1 (not tagged) | 892 | 35 | 0.03 | 305 | split by area |
| Passy Crescent Visitors Lot (OSM way 845201609) | 811 | 1 (not tagged) | 811 | 32 | 0.03 | 307 | split by area |
| West Office Building Lot (OSM way 43431137) | 847 | 1 (not tagged) | 847 | 34 | 0.03 | 308 | split by area |
| unnamed lot (OSM way 1350578089) | 734 | 1 (not tagged) | 734 | 29 | 0.03 | 310 | split by area |
| Library Lot (OSM way 1412566414) | 689 | 1 (not tagged) | 689 | 27 | 0.02 | 314 | split by area |
| unnamed lot (OSM way 181332612) | 724 | 1 (not tagged) | 724 | 29 | 0.02 | 315 | split by area |
| Calumet Lot (OSM way 251469968) | 610 | 1 (not tagged) | 610 | 24 | 0.02 | 317 | split by area |
| Lumbers North Lot (OSM way 856162984) | 651 | 1 (not tagged) | 651 | 26 | 0.02 | 318 | split by area |
| unnamed lot (OSM way 271777977) | 615 | 1 (not tagged) | 615 | 24 | 0.02 | 319 | split by area |
| unnamed lot (OSM way 879072085) | 487 | 1 (not tagged) | 487 | 19 | 0.02 | 325 | split by area |
| unnamed lot (OSM way 1087106983) | 413 | 1 (not tagged) | 413 | 16 | 0.02 | 326 | split by area |
| unnamed lot (OSM way 437299374) | 311 | 1 (not tagged) | 311 | 12 | 0.01 | 333 | split by area |
| unnamed lot (OSM way 845201606) | 344 | 1 (not tagged) | 344 | 14 | 0.01 | 334 | split by area |
| unnamed lot (OSM way 437299377) | 240 | 1 (not tagged) | 240 | 9 | 0.01 | 340 | split by area |
| unnamed lot (OSM way 879087640) | 256 | 1 (not tagged) | 256 | 10 | 0.01 | 341 | split by area |
| unnamed lot (OSM way 1350578088) | 219 | 1 (not tagged) | 219 | 9 | 0.01 | 346 | split by area |
| unnamed lot (OSM way 1350578090) | 185 | 1 (not tagged) | 185 | 7 | 0.01 | 347 | split by area |
| unnamed lot (OSM way 437299376) | 208 | 1 (not tagged) | 208 | 8 | 0.01 | 348 | split by area |
| unnamed lot (OSM way 871531741) | 195 | 1 (not tagged) | 195 | 8 | 0.01 | 349 | split by area |
| unnamed lot (OSM way 879072109) | 155 | 1 (not tagged) | 155 | 6 | 0.00 | 350 | split by area |
| unnamed lot (OSM way 1214426553) | 55 | 1 (not tagged) | 55 | 2 | 0.00 | 352 | split by area |

#### Glendon (scored from area, 31.6 m² per space)

| Facility | Footprint (m²) | Levels | Floor area (m²) | Spaces | Score | Rank | Basis |
|---|---|---|---|---|---|---|---|
| F Lot / Parc F (OSM way 44124654) | 7,856 | 1 (not tagged) | 7,856 | 249 | 0.22 | 168 | area ÷ 31.6 m² |
| G Lot / Parc G (OSM way 44124655) | 2,852 | 1 (not tagged) | 2,852 | 90 | 0.08 | 246 | area ÷ 31.6 m² |
| unnamed lot (OSM way 115566881) | 1,440 | 1 (not tagged) | 1,440 | 46 | 0.04 | 291 | area ÷ 31.6 m² |
| unnamed lot (OSM way 115568562) | 1,448 | 1 (not tagged) | 1,448 | 46 | 0.04 | 292 | area ÷ 31.6 m² |
| unnamed lot (OSM way 115568110) | 1,339 | 1 (not tagged) | 1,339 | 42 | 0.04 | 293 | area ÷ 31.6 m² |
| unnamed lot (OSM way 115566974) | 316 | 1 (not tagged) | 316 | 10 | 0.01 | 339 | area ÷ 31.6 m² |
| unnamed lot (OSM way 115568111) | 230 | 1 (not tagged) | 230 | 7 | 0.01 | 345 | area ÷ 31.6 m² |
| unnamed lot (OSM way 854638845) | 101 | 1 (not tagged) | 101 | 3 | 0.00 | 351 | area ÷ 31.6 m² |

## TMU and UTSC parking estimated from garage size (Henry, 2026-12-07)

Neither campus publishes a total space count, so Henry asked for an estimate from the size of each structure and lot. Both are now scored on parking, like York and St. George.

| Campus | Spaces | Parking est. | Score | Was |
|---|---|---|---|---|
| UTSC | 2,903 | 11,610 | 2.56 (rank 24) | 6.96 |
| TMU | 723 | 2,890 | 0.64 (rank 50) | 9.50 |

**The rule.** Spaces ≈ footprint × levels ÷ gross area per space. The gross area per space is 340 sq ft (31.6 m²), the middle of the 300–390 sq ft range in the [CCDC Boise Parking Structure Design Guidelines](https://ccdcboise.com/wp-content/uploads/2014/11/CCDC-Boise-Parking-Structure-Design-Guidelines_2016-Final-Draft-08-04-2016.pdf) (2016, section 13). That range counts "the stairs and elevators and non-parking ramps". The ranges in the table below use 300 and 390 sq ft.

Footprints are OpenStreetMap polygon areas (ODbL), measured on 2026-12-07 with a local flat projection. The OSM ids are in the table and in the build script.

**Limits of the rule.** It is written for structures, but surface lots have no ramps, stairs or elevators. So it probably undercounts surface lots. The only two OSM `capacity` tags on campus (2 spaces each) work out to 20–21 m² per space, though those are bays without aisles. **Using this rule on surface lots: accepted for now (Henry, 2026-12-07).**

### UTSC: `score_basis = parking_estimated_from_area`

| Structure | Type | Footprint (m²) | Levels | Spaces at 31.6 m² | Range |
|---|---|---|---|---|---|
| Lot A (OSM relation 21145246) | surface | 2,838 | 1 | 90 | 78–102 |
| Lot B (way 212430419) | surface | 902 | 1 | 29 | 25–32 |
| Lot C/D (way 212430499) | surface | 1,166 | 1 | 37 | 32–42 |
| Lot E (way 226442283) | surface | 1,219 | 1 | 39 | 34–44 |
| Lot G (ways 44038107, 227845037, 228425574) | surface | 33,208 | 1 | 1,051 | 917–1,192 |
| Lot J (ways 27082995, 228427016) | surface | 11,344 | 1 | 359 | 313–407 |
| Unnamed lots inside the campus outline (15 ways) | surface | 6,262 | 1 | 198 | 173–225 |
| Retail and Parking Commons (way 1504558741) | structure | 7,411 | 6 | **1,100 published**; the area rule gives 1,408 | |
| **Total** | | | | **2,903** (1,803 surface + 1,100) | 2,672–3,143 |

Which lots are included:
- **Lots on UTSC's [parking map](https://www.utsc.utoronto.ca/parking/parking-map)** that lie inside the OSM campus outline (relation 21058560) are included.
- **Lot H** is left out. The Retail and Parking Commons was built on it. Its 2024 [UTSC announcement](https://utsc.utoronto.ca/news-events/our-community/construction-underway-new-retail-and-parking-commons-u-t-scarborough) gives about 1,100 spaces on six levels, 41,523 m² gross including retail, and "set to open by June 2026". **Counting the structure at 1,100 spaces: accepted for now (Henry, 2026-12-07)**, although its opening is not confirmed.
- **North Lot and East Lot** (Pan Am Sports Centre) and **Valley Lot** are left out: they are inside the outline but not on UTSC's map.
- **Lots K and L** are not separate in OSM. They are probably among the unnamed lots.

Cross-checks:
- **The Retail and Parking Commons:** the area rule gives 1,408 spaces against 1,100 published. Its gross area includes retail, which works out to 37.7 m² per space, the top of Henry's 28–37 m² range. The published figure is used.
- **Accessible spaces:** UTSC's [accessible parking page](https://www.utsc.utoronto.ca/parking/accessible-parking) lists A 5, C+D 14, E 4 and L 5. Under O. Reg. 191/11 (below), that implies:

  | Lot | Spaces implied by accessible count | Area estimate |
  |---|---|---|
  | A | about 101–133 | 90 |
  | C/D | about 576–625 | 37 |
  | E | about 76–100 | 39 |

  So either the OSM polygons for C/D and E are incomplete or the lots carry more accessible spaces than required. Lot A agrees roughly.

### TMU: `score_basis = parking_estimated_from_accessible_spaces`

**I changed Henry's label here, and why.** The area method could not be applied to TMU:
- Four of its five facilities are underground, under other buildings. These are 288 Church St (DCC), 160 Mutual St (PIT), 240 Jarvis St (ILC) and, per OSM, 202 Jarvis St. TMU calls 202 Jarvis a surface lot.
- No footprint or level count is published for any of them.
- The 300 Victoria St garage (PKG) is described as "above-ground", but OSM has only a point for it, with no building outline. The City's [3D Massing](https://open.toronto.ca/dataset/3d-massing/) 2025 polygons at that point are large merged blocks (4,125 m² at 37.9 m and 7,933 m² at 49.8 m) that can't be attributed to the garage.
- TMU publishes no level count. A "Fourth Floor" map implies at least four.

So TMU's total is backed out of the accessible-space counts on each TMU [location page](https://www.torontomu.ca/parking/locations/). O. Reg. 191/11, s. 80.36 sets the minimum accessible spaces, as tabled in [Ottawa's by-law](https://ottawa.ca/en/living-ottawa/laws-licences-and-permits/laws/laws-z/part-c-parking-required-persons-disabilities):
- 13–100 spaces: 4%
- 101–200 spaces: 1 + 3%
- 201–1,000 spaces: 2 + 2%

The middle of each band is used:

| Facility | Type | Accessible spaces | Implied total | Used |
|---|---|---|---|---|
| 300 Victoria St (PKG) | above-ground garage | 7 (2 Type A + 5 Type B) | 167–250 | 209 |
| 288 Church St (DCC) | underground | 9 (3 + 6) | 326–375 | 351 |
| 160 Mutual St (PIT) | underground | 3 | 51–75 | 63 |
| 240 Jarvis St (ILC) | underground, permit only | 3 | 51–75 | 63 |
| 202 Jarvis St | surface lot (TMU) | 2 | 26–50 | 38 |
| **Total** | | | 621–825 | **723** |

The School of Medicine lots at 150 Central Park Dr are in Brampton, outside Toronto, and are left out.

**Caveat:** the regulation's minimums apply to parking built or redeveloped since 2016. Older garages need not meet them, so the true totals may be higher.

**Decision (Henry, 2026-12-07):** the accessible-space method is accepted for TMU. The open question of whether TMU should use this method or return to the current estimate (9.50) is closed.

## What the file is

There is one row per place that draws traffic. Every daily row is ranked on one unit, **estimated weekday vehicle trips** (`est_daily_vehicle_trips`), because car traffic is what the Volume Model predicts. `category` is information only. `impact_score` turns the estimate into a 0–10 score.

Event venues (`kind = event_venue`) keep their seating capacity but get no daily estimate and no score. They belong to a separate date-based event feature.

New columns in draft 2:
- `ward` (2022–2026 City ward)
- `residence_excluded` (residence beds taken off the headcount)
- `parking_spaces` and `parking_trips` (TTC lots)
- `base_daily_vehicle_trips` (before the Toronto adjustment)
- `ward_driver_share`
- `toronto_adjustment`
- `impact_score`
- `score_flag`

`impact_tier` is gone. Draft 3 adds the parking columns described under Parking supply. `parking_trips` is renamed `parking_trips_estimate`.

A row with no sourced size has a blank size, estimate and score. Nothing was filled in by guesswork.

## Score

`impact_score = 10 × est_daily_vehicle_trips / est(Yorkdale)`, rounded to 2 decimals. Yorkdale is 45,270 trips, so 1 point is about 4,530 weekday vehicle trips. The scale is linear, so a 5 really is half of Yorkdale's traffic. It is not capped. A row above Yorkdale would score over 10 and get `score_flag = "exceeds Yorkdale (score > 10), not capped"`. No row does in this draft. The closest are Scarborough Town Centre (9.84) and Sherway Gardens (9.70).

A linear scale bunches the long tail near 0: the median score is 0.29 and 194 rows score under 0.5. If the model would rather have the tail spread out, a log scale is the alternative, for example 10 × log(est/100) / log(Yorkdale/100). That needs a floor value chosen by hand, which is why it isn't used here.

## Method

`base_daily_vehicle_trips = size_value × trip_rate`, then `est_daily_vehicle_trips = base × toronto_adjustment`, rounded to 10. Vehicle trips count trip ends at the site, in and out.

| Category | Size measure | Rate | Rate source |
|---|---|---|---|
| Mall | Retail floor area (KSF) | `T = e^6.945 × KSF^0.502` per weekday | SANDAG curve for regional and super-regional centres |
| Hospital, general/acute | Beds | 20 per bed | SANDAG "Hospital: General" |
| Hospital, rehab / complex continuing / mental health | Beds | 3 per bed | SANDAG "Convalescent/Nursing" |
| University campus | Students, headcount minus reported residence beds | 2.4 per student | SANDAG "University (4 years)" |
| College campus | Students | 1.2 per student (not applied: no per-campus enrolment) | SANDAG "Junior College (2 years)" |
| Secondary school | Enrolment | 1.3 per student | SANDAG "High School" |
| Subway station | Weekday platform usage, plus TTC lot spaces | 0.06 per platform movement, plus 2 per occupied lot space | TTC lot strategy (2022 TTS shares, 2024 lot counts) |
| Event venue | Seats | none (see gaps) | |

The SANDAG and ITE rate sources are unchanged from draft 1. SANDAG, *(Not So) Brief Guide of Vehicular Traffic Generation Rates for the San Diego Region*, April 2002 ([copy used](https://www.sandiegocounty.gov/content/dam/sdc/pds/ceqa/LehmanTPM/38%20Appendix%20T9_SANDAG%20Trip%20Generation%20Rates.pdf)). The ITE 11th-edition cross-check values are:
- shopping centre: 37.01 per KSF
- high school: 1.94 per student
- university: 1.36 per student
- hospital: 10.77 per 1,000 sq ft only

They come from the [Palm Beach County](https://discover.pbcgov.org/engineering/traffic/PDF/Traffic%20Documents/Trip_Generation_Rates.pdf) and [Portland](https://www.portland.gov/transportation/documents/appendix-development-review-land-use-categories-and-trip-rates-2/download) tables.

### Toronto adjustment (TTS car share by ward)

TTS summary tables by area are public. DMG publishes [2022 TTS Travel Summaries for Toronto's 25 wards](https://dmg.utoronto.ca/wp-content/uploads/2025/08/2022-TTS-Travel-Summaries-Wards-Toronto-v5.1.pdf). Each ward's "Trips to Area" page gives the mode split of all 24-hour trips ending in the ward. `ward_driver_share` is its auto-driver share.

SANDAG rates come from car-dependent suburban sites, so they are treated as describing a site with Yorkdale's ward share: Ward 8, 0.47. That gives `toronto_adjustment = ward_driver_share / 0.47`. Yorkdale's adjustment is 1, so the score doesn't depend on what the true SANDAG-equivalent share is. It only uses the ratios between wards.

| Ward | Share | Ward | Share | Ward | Share | Ward | Share | Ward | Share |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 0.58 | 6 | 0.56 | 11 | 0.21 | 16 | 0.54 | 21 | 0.55 |
| 2 | 0.58 | 7 | 0.47 | 12 | 0.33 | 17 | 0.54 | 22 | 0.55 |
| 3 | 0.57 | 8 | 0.47 | 13 | 0.19 | 18 | 0.46 | 23 | 0.55 |
| 4 | 0.30 | 9 | 0.28 | 14 | 0.32 | 19 | 0.37 | 24 | 0.50 |
| 5 | 0.50 | 10 | 0.21 | 15 | 0.49 | 20 | 0.50 | 25 | 0.55 |

Stations are not adjusted: their rates already come from Toronto access shares. Rows outside Toronto's wards would get no adjustment and no score. In this draft the only such rows are Highway 407 and Vaughan Metropolitan Centre stations, and stations are scored anyway.

### Universities: student car share and residences

StudentMoveTO 2019 publishes each university's share of students who mainly travel to campus by transit: U of T 57% (all three campuses together), York 72%, TMU 77%, OCAD 74%. One minus that share is an upper bound on the student car share, because the remainder also includes walking and cycling. Where this bound is lower than the ward share, it replaces the ward share. The row's `trip_rate_source` notes it.
- York Keele: bound 0.28, ward 7 share 0.47, so the adjustment is 0.596.
- Glendon: bound 0.28.
- UTSC: bound 0.43, ward 25 share 0.55, so the adjustment is 0.915.
- TMU and St. George: the ward share (0.19 and 0.21) is already lower than the bound, so the ward share is used.

No published per-campus car share was found. StudentMoveTO reports a 19% car share only across all ten institutions combined.

Residence beds come off the headcount where the university reports them: UTSC 1,500 ("over 1,500") and TMU 1,144. St. George and York Keele are not adjusted. See the gaps.

The effect is large. TMU drops from 109,180 to 43,030 trips. Each St. George quarter drops from 41,950 to 18,740. Each York Keele third drops from 42,900 to 25,560.

### Stations and commuter lots

The flat 5% car-access share is replaced by two parts:
- **Drop-off:** 3% of subway customers arrive as auto passengers (2022 TTS, quoted in the TTC [Commuter Parking Lot Strategy](https://www.toronto.ca/legdocs/mmis/2025/ttc/bgrd/backgroundfile-255188.pdf), p. 11). A drop-off is a car arriving and leaving, so 0.03 × 2 = **0.06 vehicle trip ends per platform movement**, applied to every station.
- **Parking:** for stations with a TTC lot, Attachment 1 of the same report gives each lot's spaces and 2024 average weekday peak occupancy. `parking_trips = Σ spaces × occupancy × 2`. The 2 is an assumption: each occupied space is one arrival and one departure per weekday, with no turnover. Occupancy above 100% (Kipling, Islington, Keele, Highway 407) is used as reported. Closed lots (Victoria Park, the Kennedy lot now used for buses, one Warden lot) count 0. Yorkdale's 1,010 spaces have no reported occupancy and are assumed full.

| Station | Lot spaces | Parking trips | Total est. | Score |
|---|---|---|---|---|
| Finch | 3,205 | 3,887 | 8,190 | 1.81 |
| Kipling | 1,112 | 2,478 | 8,070 | 1.78 |
| Islington | 735 | 1,402 | 3,180 | 0.70 |
| Yorkdale | 1,010 | 2,020 | 3,180 | 0.70 |
| Highway 407 | 589 | 1,194 | 1,790 | 0.40 |
| Sheppard West | 632 | 581 | 1,570 | 0.35 |
| Pioneer Village | 1,881 | 542 | 1,550 | 0.34 |
| Warden | 1,071 | 515 | 1,640 | 0.36 |

The 2% TTS parker share is no longer applied separately, because those parkers are the lot trips. Line 3's former lots at Lawrence East and Ellesmere now serve the busway and aren't attached to any row.

### Hospitals: why beds are still used

Henry asked for estimates from daily visits, outpatient and emergency. A consistent per-site source wasn't found. CIHI's emergency-department data has no facility-level counts, and outpatient visits by site are not published in one place.

What exists is scattered annual ED counts from Wikipedia articles and hospital fact sheets. They cover different years, and some are counts for a whole network rather than one site:

| Site | ED visits a year | Year |
|---|---|---|
| Toronto Western | 46,000 | undated |
| Mount Sinai | 59,700 | 2019–20 |
| St. Joseph's | 97,000 (and 272,000 outpatient) | undated |
| North York General | 118,800 | 2019–20 |
| Humber River | 135,000 | undated |
| Michael Garron | 80,000 (and 265,000 outpatient) | 2019–20 |
| Etobicoke General | 70,000 | undated |
| Sunnybrook | 57,500 | 2024–25 |
| Unity Health | 158,351 (network) | 2024–25 |
| Scarborough Health Network | about 220,000 (network) | undated |

These cover under half the hospital rows, and no sourced vehicle-trips-per-visit rate was found to convert them. Draft 2 therefore keeps the bed-based rate, adjusted by ward like every other row, and lists visits as a gap. The figures above are a cross-check only and are not in the CSV.

The ward adjustment already moves the downtown hospitals down a long way. Toronto General drops from 9,420 to 4,210 trips (score 0.93).

Each hospital is its own row with its own score. There are no cluster totals.

## Parking supply: second measure (draft 3)

This is a second size measure for each site, independent of floor area, beds or students. Henry asked for it because the Eaton Centre's 3.90 looks low. **`impact_score` is unchanged.** Henry will choose which measure, or which combination, to use.

`parking_trips_estimate = parking_spaces × parking_turnover × 2` (in and out), rounded to 10. No Toronto adjustment is applied, because a site's parking supply already reflects local car use.

New columns:
- `parking_spaces`: the site's own garages and lots
- `parking_source_url`
- `parking_occupancy`: TTC lots only, the only place it's published
- `parking_turnover`
- `parking_turnover_source`
- `parking_trips_estimate`
- `parking_vs_current`: parking estimate ÷ current estimate
- `parking_flag`: set when the ratio is above 2 or below 0.5
- `nearby_public_parking`

### Turnover

Turnover is the number of different cars that use one space in a day. No published turnover was found for malls, hospitals or universities as land uses. The ITE *Parking Generation* manual is paywalled, and a US DOT garage-planning report that has a turnover table could not be downloaded.

The only published figures found are in the *Parking Handbook for Small Communities*, as quoted in Paradigm's [Town of Orangeville Downtown Parking Study](https://downtownorangeville.ca/wp-content/uploads/2022/12/Paradigm_160880_TOrangeville_Parking_Study_-_Final_Report1.pdf) (2017, section 3). It says: "Turnover rates of five to seven cars per day per space represent acceptable activity in retail areas … Turnover rates in off-street parking facilities will normally be lower. In office areas, the turnover may be one to two cars per space per day." These are on-street, downtown figures, so they are rough proxies at best.

| Land use | Turnover used | Basis |
|---|---|---|
| Mall | 5 | low end of the retail range, because off-street is "normally lower" |
| University | 2 | top of the office range, used as a proxy for all-day staff and students. **Accepted for now (Henry, 2026-12-07).** |
| Hospital | 2 | top of the office range. Visitors turn over faster, so this is a low bound. |
| TTC lot | 1 per occupied space × 2024 occupancy | as in draft 2 |

Turnover scales every row of a category by the same factor. Comparisons within one category therefore don't depend on it. Comparisons between categories do.

### Side-by-side: top 40

The current estimate is the draft-2 estimate behind `impact_score`. `—` means no sourced space count was found.

| # | Site | Current est. | Score | Spaces (source) | Parking est. | Ratio | >2x apart |
|---|---|---|---|---|---|---|---|
| 1 | Yorkdale | 45,270 | 10.00 | 8,000 (RCC 2017) | 80,000 | 1.77 | |
| 2 | Scarborough Town Centre | 44,550 | 9.84 | 5,708 (RCC 2017) | 57,080 | 1.28 | |
| 3 | Sherway Gardens | 43,890 | 9.70 | 5,161 (RCC 2017) | 51,610 | 1.18 | |
| 4 | TMU | 43,030 | 9.50 | — | | | |
| 5 | Fairview Mall | 35,890 | 7.93 | 4,588 (RCC 2017) | 45,880 | 1.28 | |
| 6 | Woodbine Mall | 35,550 | 7.85 | — | | | |
| 7 | UTSC | 31,530 | 6.96 | — | | | |
| 8 | Cloverdale Mall | 28,360 | 6.26 | — | | | |
| 9 | Lawrence Allen Centre | 27,410 | 6.06 | — | | | |
| 10 | Shops at Don Mills | 27,320 | 6.03 | 1,080 (LoopNet listing) | 10,800 | 0.40 | yes, parking lower |
| 11 | Stock Yards Village | 26,320 | 5.81 | 1,854 (builder, Traugott) | 18,540 | 0.70 | |
| 12 | Sunnybrook | 26,270 | 5.80 | — | | | |
| 13 | Cedarbrae Mall | 26,180 | 5.78 | — | | | |
| 14 | Centerpoint Mall | 25,730 | 5.68 | 2,258 (Wikipedia) | 22,580 | 0.88 | |
| 15–17 | York Keele, each third | 25,560 | 5.65 | 2,567 (7,700 ÷ 3, York Parking) | 10,270 | 0.40 | yes, parking lower |
| 18 | Bayview Village | 25,440 | 5.62 | 2,164 (RCC 2017) | 21,640 | 0.85 | |
| 19 | Bridlewood Mall | 23,880 | 5.27 | — | | | |
| 20 | Agincourt Mall | 21,890 | 4.84 | — (Wikipedia's 1,700 is marked "citation needed") | | | |
| 21 | East York Town Centre | 20,780 | 4.59 | 1,332 (Morguard leasing) | 13,320 | 0.64 | |
| 22 | Parkway Mall | 20,590 | 4.55 | — | | | |
| 23 | Woodside Square | 20,310 | 4.49 | 1,500 (Wikipedia) | 15,000 | 0.74 | |
| 24–27 | U of T St. George, each quarter | 18,740 | 4.14 | 550 (2,198 ÷ 4, U of T Transportation Services) | 2,200 | 0.12 | yes, parking lower |
| 28 | Eglinton Square | 18,650 | 4.12 | — | | | |
| 29 | **Toronto Eaton Centre** | 17,670 | 3.90 | 1,300 (RCC 2017) | 13,000 | 0.74 | |
| 30 | Humber River | 16,090 | 3.55 | — | | | |
| 31 | Dufferin Mall | 14,910 | 3.29 | 1,425 (Primaris, Feb 2023) | 14,250 | 0.96 | |
| 32 | North York General | 12,780 | 2.82 | — | | | |
| 33 | Union station | 10,990 | 2.43 | no own parking | | | |
| 34 | Galleria | 9,430 | 2.08 | — | | | |
| 35 | Yonge station | 8,510 | 1.88 | no own parking | | | |
| 36 | Michael Garron | 8,270 | 1.83 | 400 (new garage only, TEHN news) | 1,600 | 0.19 | yes, parking lower (partial count) |
| 37 | Finch station | 8,190 | 1.81 | 3,205 TTC (occupancy 0.61) | 3,887 (part of current) | n/a | |
| 38 | Kipling station | 8,070 | 1.78 | 1,112 TTC (occupancy 1.11) | 2,478 (part of current) | n/a | |
| 39 | Bloor station | 7,900 | 1.75 | no own parking | | | |
| 40 | Etobicoke General | 7,650 | 1.69 | — | | | |

Station lot trips are already part of the station estimate, so stations get no ratio.

**What it shows:**
- **Malls agree within 2x** wherever both measures exist: ratios run from 0.64 to 1.77, apart from Shops at Don Mills at 0.40. With turnover 5, the parking measure would widen Yorkdale's lead (80,000 against 57,080 for Scarborough Town Centre).
- **The Eaton Centre's parking estimate is lower, not higher.** It has 1,300 spaces for about 2.1 million sq ft of floor area, so parking gives 13,000 trips against the current 17,670. Two Green P garages within 300 m add 873 spaces (see below). Even counting them all as Eaton Centre parking gives about 21,700 trips, a score of about 4.8. Parking supply doesn't support raising the Eaton Centre much. Most of its visitors don't arrive by car, which is what the ward adjustment already assumes.
- **Universities and hospitals are 2.5x to 8x lower by parking.** At turnover 2:
  - St. George is 0.12 of the current estimate.
  - York Keele is 0.40.
  - Michael Garron is 0.19, from a partial space count.

  Either the turnover proxy is too low for these uses, or the trip-rate estimates are still too high. Parking supply on its own can't say which. St. George's 2,198 spaces suggest its current 75,000 trips across four quarters is far too high.

### Public garages near downtown sites

`nearby_public_parking` lists Green P car parks within 300 m of every row in Wards 10, 11 and 13. They come from Toronto Open Data, [Green P Parking](https://open.toronto.ca/dataset/green-p-parking/), 2019, the latest year published (OGL – Toronto). They are listed separately and **not added** to the site's total. The file has Google Street View fields, which are not used.

OSM `amenity=parking` with a `capacity` tag was also checked through Overpass (ODbL). Near these sites it held only small lots and U of T's own Landmark Garage (237 spaces, already part of U of T's 2,198), so nothing from OSM is in the CSV.

| Site | Within about 300 m | Plausibly serves it? |
|---|---|---|
| Eaton Centre | Green P 20 Dundas Square (253, 237 m); Green P 37 Queen St E (620, 279 m) | Yes for both: across Yonge and across Queen from the mall. Nathan Phillips Square garage (2,027) is 368 m away, outside the radius, and mostly serves City Hall and offices. |
| TMU | Green P 20 Dundas Square (253) at 305 m, just outside the radius | Partly. TMU's own garages (300 Victoria St, 160 Mutual St) have no published capacity. |
| Union station | Green P 40 York St (312, 173 m) | Weakly. It is a downtown office garage. |
| Yonge and Bloor stations | Green P 20 Charles St E (641, 144–213 m) | Weakly. It mostly serves Yonge-Bloor offices and shops. |
| St. George stations, Varsity Stadium | Green P 9 Bedford Rd (399, 148–222 m) | Yes for Varsity events. Weakly for the station. |
| St. Michael's Hospital | Green P 37 Queen St E (620, 60 m) | Yes. It is across the street. |
| Mount Sinai, Princess Margaret, SickKids, Toronto Western | small Green P lots (27–91 spaces) | Marginal. Hospital-owned garages are the main supply and have no published counts. |

### Parking gaps

No sourced space count was found for:
- TMU, UTSC and all hospitals except Michael Garron (Sunnybrook, Humber River, North York General, Etobicoke General and the downtown hospitals)
- Woodbine Mall, Cloverdale, Lawrence Allen, Cedarbrae, Bridlewood, Agincourt, Parkway, Eglinton Square and Galleria

Space counts that need care:
- **Michael Garron:** 400 is only the new garage. The Emergency lot is extra.
- **York:** 7,700 covers Keele and Glendon together. Another York page says about 9,200.
- **Shops at Don Mills:** 1,080 comes from a commercial listing, not the owner.
- **RCC figures** are from 2017.

The parking estimate has no Toronto-measured turnover. A published regional mall or hospital turnover from a Toronto parking or traffic study would replace the proxies.

## Sources and licences, by kind

| Kind | Size figure | Coordinates | Licence / note |
|---|---|---|---|
| Stations, Lines 1, 2, 4 | TTC [Subway Ridership 2024–2025](https://pw.ttc.ca/-/media/Project/TTC/DevProto/Documents/Home/Transparency-and-accountability/Subway-Ridership-20242025.pdf): customers to and from each platform, typical weekday Sep 2024 – Nov 2025. Interchanges are listed once per line, as in the TTC table. | `reference/rapid_transit_stations.csv` from branch `ticket-20-features` (TTC GTFS) | TTC website, no open licence stated; only the numbers are copied. GTFS coordinates: OGL – Toronto. |
| Stations, Line 3 (closed 2023-07-24) | [TTC Ridership – Subway-Scarborough RT Station Usage](https://open.toronto.ca/dataset/ttc-ridership-subway-scarborough-rt-station-usage/), 2017 file | as above (Kennedy Line 3 reuses the Line 2 Kennedy point) | OGL – Toronto |
| Secondary schools | Ontario [School enrolment by grade](https://data.ontario.ca/dataset/school-enrolment-by-grade), 2024–25, TDSB and TCDSB secondary schools, all grades summed | City [School Locations – All Types](https://open.toronto.ca/dataset/school-locations-all-types/), matched by name (23 names mapped by hand, mostly schools sharing a building; schools sharing a building are summed into one row) | OGL – Ontario (counts rounded to 5; "<10" counted as 0); OGL – Toronto |
| Hospitals, single-site corporations | CIHI [Hospital Beds 2024–2025](https://www.cihi.ca/sites/default/files/document/hospital-beds-2024-2025-data-tables-en.xlsx), Table 1, Total Hospital Beds | OSM via Nominatim or Wikipedia | CIHI terms; facts only. CIHI reports Ontario by corporation, not site. |
| Hospitals, sites of multi-site corporations (UHN, Sinai, Unity, SHN, Osler) | Wikipedia infobox `beds` per site | OSM via Nominatim or Wikipedia | Wikipedia CC BY-SA, facts only; URL in each row |
| Malls | Wikipedia: the five majors from the retail-space table in [List of shopping malls in Toronto](https://en.wikipedia.org/wiki/List_of_shopping_malls_in_Toronto); the rest from each mall's infobox `floor_area` | Wikipedia | Wikipedia CC BY-SA, facts only. Figures are undated, so `size_year` is blank. |
| Universities | [U of T Quick Facts](https://www.utoronto.ca/about-u-of-t/quick-facts) (Fall 2025–26 by campus); [Universities Canada enrolment by university](https://www.univcan.ca/universities/facts-and-stats/enrolment-by-university/) (Fall 2026 headcount, full plus part time); [York Glendon page](https://www.yorku.ca/glendon/strategicdirection/) (1,343 undergraduates, 2025–26) | OSM via Nominatim (named buildings); OCAD from City school locations | Institutional web pages, facts only; OSM ODbL |
| College campuses | none found | City school locations | OGL – Toronto |
| Car share by ward | DMG, [2022 TTS Travel Summaries, Wards – Toronto, v5.1](https://dmg.utoronto.ca/wp-content/uploads/2025/08/2022-TTS-Travel-Summaries-Wards-Toronto-v5.1.pdf), "Trips to Area", auto-driver share of all 24-hour trips | Ward of each row from City [Wards](https://open.toronto.ca/dataset/city-wards/) polygons | DMG publication, facts only; OGL – Toronto |
| Commuter lots | TTC [Commuter Parking Lot Strategy](https://www.toronto.ca/legdocs/mmis/2025/ttc/bgrd/backgroundfile-255188.pdf), Attachment 1: spaces and 2024 average weekday peak occupancy per lot | station row | TTC report to the Board, facts only |
| Student transit share | [StudentMoveTO 2019 results](https://www.torontomu.ca/city-building/news-research/2020/10/StudentMoveTO-survey-results/) | | facts only |
| Residence beds | UTSC: [U of T Quick Facts](https://www.utoronto.ca/about-u-of-t/quick-facts) ("over 1,500"); TMU: [TMU news release, Nov 2025](https://www.torontomu.ca/media/releases/2025/11/roronto-metropolitan-university-to-double-student-housing-with-new-bond-street-residence/) ("approximately 1,144") | | facts only |
| Event venues | Wikipedia infobox `capacity` | Wikipedia; City [Places of Interest](https://open.toronto.ca/dataset/places-of-interest-and-toronto-attractions/) for Budweiser Stage and Woodbine; OSM for Varsity | Wikipedia CC BY-SA, facts only |

No Google data was used anywhere. OSM coordinates are ODbL: if this file is published as a database, the OSM-sourced coordinates carry ODbL's share-alike terms (the `licence_note` column marks each one).

## How large campuses were split

- **U of T St. George** (69,921 students): four points, each given a quarter. South: Medical Sciences Building, King's College Circle. West: Sidney Smith Hall, St. George St. North-west: Robarts Library near Bloor. North-east: Victoria University on Queen's Park.
- **York Keele** (53,627 = York's Fall 2026 headcount of 54,970 minus Glendon's 1,343 undergraduates): three points, a third each. Central: Vari Hall. West: Lassonde Building. East: Seymour Schulich Building.
- **Glendon, UTSC, TMU and OCAD:** one point each. TMU is compact, about 600 m across.

The equal split is an assumption, not a measurement. Per-building or per-faculty headcounts would replace it.

## Coverage gaps

- **Hospital visits:** no consistent per-site daily visit counts (ED plus outpatient) and no vehicle-trips-per-visit rate were found (see above). Beds are still used.
- **Hospital beds by site:** none for St. Joseph's, SHN General and Birchmount, or Queensway. CIHI reports only corporation totals: Unity 1,196, SHN 925.
- **Per-campus student car share:** not published. The StudentMoveTO transit share is per university (U of T covers three campuses), and its complement is only an upper bound.
- **Residence beds:** York Keele has no total; only "1,500+" for one complex (QUAD) was found. St. George figures are approximate or undated (about 10,300 across three campuses in Oct 2023; 6,496, undated). Neither is subtracted.
- **College enrolment by campus:** none for Humber, George Brown, Seneca or Centennial, so 15 rows have no score.
- **Lines 5 and 6:** no ridership yet, so 43 station rows have no score.
- **Event venues:** there is no Toronto game-day auto share or occupancy, so there is no per-event estimate (9 rows).
- **Malls without a sourced floor area:** the list is unchanged from draft 1: Gerrard Square, Yonge Eglinton Centre, College Park, Shoppers World Danforth, Westway, Yorkgate, Jane-Finch, Albion, Malvern, North York Sheridan, Splendid China, Dragon Centre, Majestic City and the PATH.
- **Lot gaps:** Yorkdale lot occupancy is not reported (assumed full). Lot turnover and kiss-and-ride counts per station are not published, so the 2-trips-per-space figure is an assumption.
- **Schools, "other" generators, French-language schools, point-in-time sizes:** as in draft 1.

## Please check

1. **Linear vs log score.** With a linear score, schools (max 0.72) and most stations sit near 0. Is that what the Volume Model should see, or do you want a log score with a stated floor?
2. **Malls dominate the top.** Malls hold 17 of the top 25 places. Scarborough Town Centre (9.84) and Sherway (9.70) are within 3% of Yorkdale because their wards have higher car shares (1.17 and 1.21) than Yorkdale's.
3. **TMU is still 4th (9.50).** That is 44,347 students (including 9,553 part-time) × 2.4 × 0.404. The ward share of all trips to Ward 13 is probably still too high for students: StudentMoveTO gives TMU 77% transit. One point carries the whole campus.
4. **The ward share is blunt.** It describes all trips into a ward, not trips to this site. Toronto Eaton Centre (3.90) and Union (2.43) sit below small suburban malls like Parkway (4.55). Galleria is 2.08 on its pre-2020 size; its indoor mall closed in 2020.
5. **The Yorkdale anchor assumption.** SANDAG rates are assumed to match a site with Yorkdale's ward share (0.47). Any other reference share would scale every non-station row against stations. Stations are not adjusted.
6. **Small malls score 4–6.** The mall curve is extended below 400,000 sq ft (Parkway, Woodside, Eglinton Square, East York Town Centre).
7. **Sunnybrook 5.80 (26,270)** is the whole corporation's 1,260 beds, including Holland Centre and St. John's Rehab, all placed at the Bayview campus. Its 57,500 ED visits a year don't suggest a site bigger than Humber River (135,000 ED visits, 3.55).
8. **Women's College (0.61) and CAMH (0.15).** Both are mostly ambulatory, so a per-bed rate fits them badly in both directions.
9. **Hennick Humber 675 beds** is the CIHI corporation total.
10. **The York Keele headcount** includes Markham campus students. Residences are not subtracted.
11. **Lot assumptions.** 2 trips per occupied space, Yorkdale's lot assumed full, and occupancy over 100% used as reported. Pioneer Village's 1,881 spaces are only 14% used.
12. **Interchange stations** still count transfers on each platform, which inflates the drop-off term at Bloor-Yonge, St. George, Sheppard-Yonge, Spadina and Kennedy.
13. **Eaton Centre floor area and Lawrence Allen's "1989"** date are as in draft 1.
14. **Draft 3, parking turnover proxies:** malls 5, universities and hospitals 2, all from one small-communities handbook quoted in an Orangeville study. They are the weakest number in the parking measure.
15. **Draft 3, the Eaton Centre:** parking supply points lower (13,000), not higher. Should the two nearby Green P garages count toward it?
16. **Draft 3, universities and hospitals:** parking is 2.5x to 8x below the current estimates. Is the trip rate too high, or the turnover proxy too low?

## Build notes

The CSV is built by [`python/scripts/build_trip_generators.py`](../../python/scripts/build_trip_generators.py) (sources in its docstring) from downloaded files and hand-entered figures, accessed 2026-12-06 and 2026-12-07. Run it from `python/` with `--stations` pointing at `rapid_transit_stations.csv` from `ticket-20-features` until that branch is merged. School name matching normalised names, preferred secondary-school records when names collided, and used a hand map for 23 school names. Left unmatched: Msgr Fraser Northeast and Southwest, the Msgr Fraser Orientation Centre, St Anne Catholic Academy (Sr), St Martin, Alternative Scarborough Education 1, CALC, Caring and Safe Schools 1 and 2, the Native Learning Centre, the North East, North West and South East alternative schools, Subway Academy II, and the Scarborough Centre for Alternative Studies.
