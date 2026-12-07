"""Prepare the West Yorkshire geography layers for the 'West Yorkshire geographies' dashboard tab.

Reads the West Yorkshire boundary files (BOUNDARY_DIR, made from the
ONS / NHS / police / council downloads), takes the MOST RECENT vintage of each layer listed in LAYERS,
simplifies it for the web, tags every feature with the West Yorkshire district it sits in, and works
out how well each pair of polygon layers nests ("stacks").

Outputs (boundary_data/west_yorkshire_dashboard/):
  <layer_id>.geojson   simplified layer, WGS84, columns: code, name, district
  layers.csv           one row per layer: service group, label, vintage, source and dates, unit counts
  nesting.csv          for each pair of polygon layers: % of units of A that sit within one unit of B

Run with the dashboard environment, then re-render the site:
  python fetch_service_points.py                       # optional: refresh GP practice / hospital points
  ~/anaconda3/envs/dashboard_env/bin/python make_geography_layers.py   # add --no-nesting to skip the slow step
  cd dashboard && QUARTO_PYTHON=~/anaconda3/envs/quarto_env/bin/python quarto render
"""
import glob, os, re, warnings
import geopandas as gpd
import pandas as pd

warnings.filterwarnings("ignore")
HERE = os.path.dirname(os.path.abspath(__file__))
# folder of West Yorkshire-filtered boundary downloads (01_census, 02_administrative, 03_health, ...)
SRC = os.environ.get("BOUNDARY_DIR", os.path.join(HERE, "boundary_data", "west_yorkshire_boundaries"))
OUT = os.path.join(HERE, "boundary_data", "west_yorkshire_dashboard")
BNG = 27700

WY = {"E08000032": "Bradford", "E08000033": "Calderdale", "E08000034": "Kirklees",
      "E08000035": "Leeds", "E08000036": "Wakefield"}
CRAVEN = "E07000163"

# id, service group, label, file prefix (latest vintage is picked), simplify tolerance (m)
# code/name columns are found automatically (XXnnCD / XXnnNM, CODE / NAME) unless given.
LAYERS = [
    # Census & statistical
    dict(id="oa",    group="Census", label="Output Areas (OA)",               prefix="01_census/output_areas_", tol=8),
    dict(id="lsoa",  group="Census", label="LSOAs",                           prefix="01_census/lsoa_", tol=10,
         note="2021 LSOAs shown; data keyed on 2011 LSOAs (e.g. IMD 2019) need the 2011 to 2021 lookup"),
    dict(id="msoa",  group="Census", label="MSOAs",                           prefix="01_census/msoa_", tol=15),
    dict(id="bua",   group="Census", label="Built-up areas",                  prefix="01_census/built_up_areas_", tol=15),
    dict(id="ttwa",  group="Census", label="Travel to Work Areas",            prefix="01_census/travel_to_work_areas_", tol=40),
    # Local government
    dict(id="ward",  group="Local government", label="Electoral wards",       prefix="02_administrative/wards_", tol=15),
    dict(id="lad",   group="Local government", label="Local authority districts", prefix="02_administrative/local_authority_districts_", tol=30),
    dict(id="par",   group="Local government", label="Parishes",              prefix="02_administrative/parishes_", tol=20),
    dict(id="cauth", group="Local government", label="Combined authority",    prefix="02_administrative/combined_authorities_", tol=40),
    dict(id="pcon",  group="Local government", label="Westminster constituencies", prefix="02_administrative/westminster_constituencies_", tol=30),
    dict(id="rgn",   group="Local government", label="Region",                prefix="02_administrative/regions_", tol=80),
    # Health
    dict(id="sicbl", group="Health", label="Sub-ICB locations (places)",       prefix="03_health/sub_icb_locations_", tol=30),
    dict(id="icb",   group="Health", label="Integrated Care Board",            prefix="03_health/integrated_care_boards_", tol=40),
    dict(id="ccg",   group="Health", label="CCGs (former, to 2022)",           prefix="03_health/clinical_commissioning_groups_", tol=30),
    dict(id="cal",   group="Health", label="Cancer alliance",                  prefix="03_health/cancer_alliances_", tol=60),
    dict(id="nhser", group="Health", label="NHS England region",               prefix="03_health/nhs_england_regions_", tol=80),
    # Police, fire & safety
    dict(id="pnb",   group="Police & safety", label="Police neighbourhoods",   prefix="02_administrative/police_neighbourhoods_", tol=30,
         code="neighbourhood_id", name="neighbourhood_name"),
    dict(id="csp",   group="Police & safety", label="Community safety partnerships", prefix="02_administrative/community_safety_partnerships_", tol=30),
    dict(id="pfa",   group="Police & safety", label="Police force area",       prefix="02_administrative/police_force_areas_", tol=40),
    dict(id="fra",   group="Police & safety", label="Fire and rescue authority", prefix="02_administrative/fire_rescue_authorities_", tol=40),
    # Service locations (points) – from fetch_service_points.py (GP, hospitals) and DfE GIAS (schools)
    dict(id="gp",    group="Service locations", label="GP practices",          prefix="05_points/gp_practices_", tol=0,
         code="code", name="name", detail="postcode", points=True),
    dict(id="hosp",  group="Service locations", label="Hospitals",             prefix="05_points/hospitals_", tol=0,
         code="code", name="name", detail="trust", points=True,
         extra=["trust", "trust_code", "postcode", "trust_type", "category", "site_type", "emergency", "label"]),
    dict(id="gpbr",  group="Service locations", label="GP branch surgeries",   prefix="05_points/gp_branch_surgeries_", tol=0,
         code="code", name="name", detail="postcode", points=True),
    dict(id="pharm", group="Service locations", label="Community pharmacies",  prefix="05_points/pharmacies_", tol=0,
         code="code", name="name", detail="postcode", points=True),
    dict(id="dent",  group="Service locations", label="NHS dental practices",  prefix="05_points/dental_practices_", tol=0,
         code="code", name="name", detail="postcode", points=True),
    dict(id="uc",    group="Service locations", label="Urgent care / walk-in centres", prefix="05_points/urgent_care_", tol=0,
         code="code", name="name", detail="postcode", points=True, dedupe="postcode"),
    dict(id="care",  group="Service locations", label="Care homes",            prefix="05_points/care_homes_", tol=0,
         code="code", name="name", detail="postcode", points=True),
    dict(id="police", group="Service locations", label="Police stations",      prefix="05_points/police_stations_", tol=0,
         code="postcode", name="address", detail="neighbourhood", points=True),
    dict(id="schools", group="Service locations", label="Schools (open)",      prefix="05_points/schools_gias_", tol=0,
         code="URN", name="EstablishmentName", detail="PhaseOfEducation (name)", points=True,
         keep={"EstablishmentStatus (name)": ["Open", "Open, but proposed to close"]}),
    # Bradford local
    dict(id="caz",   group="Bradford local", label="Bradford Clean Air Zone",  prefix="04_bradford_local/bradford_clean_air_zone", tol=5,
         code="OBJECTID", name=None),
    dict(id="smoke", group="Bradford local", label="Smoke control areas",      prefix="04_bradford_local/bradford_smoke_control", tol=5,
         code="OBJECTID", name="CONNAME"),
    # Bradford family hubs – catchments are APPROXIMATE (KNN tessellation of postcode samples checked
    # against the council's postcode tool, ~83-85% accurate at inter-hub edges); copied from
    # Bradford_SEND_context/data/bradford_family_hubs_*.geojson
    dict(id="fhub",  group="Bradford local", label="Family hub catchments (approx.)", prefix="04_bradford_local/bradford_family_hub_catchments_", tol=0,
         code="hub", name="name", detail="postcode_count",
         note="Calculated from postcode sampling, not an official boundary (~83-85% accurate at hub edges)"),
    dict(id="fhsite", group="Service locations", label="Family hub sites",   prefix="05_points/bradford_family_hub_sites_", tol=0,
         code="postcode", name="name", detail="service_type", points=True),
]

# Stacking chains (finest -> coarsest) shown on the stacking map: only geographies DESIGNED to nest exactly
CHAINS = {
    "Census: OA → LSOA → MSOA → district": ["oa", "lsoa", "msoa", "lad"],
    "Council: ward → district → combined authority → region": ["ward", "lad", "cauth", "rgn"],
    "Health: LSOA → Sub-ICB → ICB → NHS region": ["lsoa", "sicbl", "icb", "nhser"],
    "Police: neighbourhood → CSP → force area": ["pnb", "csp", "pfa"],
}

MON = {"01": "Jan", "02": "Feb", "03": "Mar", "04": "Apr", "05": "May", "06": "Jun",
       "07": "Jul", "08": "Aug", "09": "Sep", "10": "Oct", "11": "Nov", "12": "Dec"}


def latest(prefix):
    files = [f for f in glob.glob(os.path.join(SRC, prefix + "*.geojson"))]
    if not files:
        return None, ""
    def key(f):
        m = re.search(r"_(\d{4})-(\d\d)_", os.path.basename(f))
        return (m.group(1), m.group(2)) if m else ("9999", "99")   # undated (e.g. 'current') sorts last = latest
    f = sorted(files, key=key)[-1]
    m = re.search(r"_(\d{4})-(\d\d)_", os.path.basename(f))
    d8 = re.search(r"_(\d{4})(\d\d)(\d\d)", os.path.basename(f))
    vintage = (f"{MON[m.group(2)]} {m.group(1)}" if m else
               f"{int(d8.group(3))} {MON[d8.group(2)]} {d8.group(1)}" if d8 else "current")
    return f, vintage


def pick(cols, own, kind):
    """First XXnnCD / XXnnNM column (the layer's own code), else CODE / NAME."""
    c = [x for x in cols if re.match(rf"^[A-Z]+\d\d{kind}$", x)]
    if c:
        return c[0]
    return own if own in cols else None


os.makedirs(OUT, exist_ok=True)

# District polygons (5 West Yorkshire LADs + Craven where present) for tagging features
lad_file, _ = latest("02_administrative/local_authority_districts_")
lad = gpd.read_file(lad_file).to_crs(BNG)
lad_code = pick(lad.columns, "CODE", "CD")
craven_file = os.path.join(SRC, "02_administrative/local_authority_districts_2022-12_BGC_westyorks.geojson")
districts = lad[lad[lad_code].isin(WY)][[lad_code, "geometry"]].rename(columns={lad_code: "lad"})
if os.path.exists(craven_file):
    old = gpd.read_file(craven_file).to_crs(BNG)
    oc = pick(old.columns, "CODE", "CD")
    districts = pd.concat([districts, old[old[oc] == CRAVEN][[oc, "geometry"]].rename(columns={oc: "lad"})])
districts["district"] = districts["lad"].map({**WY, CRAVEN: "Craven (N Yorks)"})
WY_MASK = districts[districts["lad"].isin(WY)].union_all() if hasattr(districts, "union_all") else districts[districts["lad"].isin(WY)].unary_union

import json, urllib.request, datetime
PUB_CACHE = os.path.join(OUT, "arcgis_item_dates.json")
pub_cache = json.load(open(PUB_CACHE)) if os.path.exists(PUB_CACHE) else {}

# Overview ("about") pages for each source, rather than the raw download / API links
OVERVIEW = {
    "data.police.uk/api/west-yorkshire/neighbourhoods": "https://data.police.uk/about/#neighbourhoods",
    "directory.spineservices.nhs.uk": "https://digital.nhs.uk/services/organisation-data-service",
    "files.digital.nhs.uk": "https://digital.nhs.uk/data-and-information/publications/statistical/estates-returns-information-collection",
    "ea-edubase-api-prod": "https://get-information-schools.service.gov.uk/Downloads",
}

def overview_link(item, url, m):
    """Landing page for a layer: the ONS Geoportal / Bradford hub dataset page, or the source's overview page."""
    if item and "6BsumkdKnml1ntNV" in url:                 # census 2021 boundaries: ONS alpha geoportal
        layer = url.rstrip("/").split("/")[-1]
        return f"https://alpha-ons-geoportal.hub.arcgis.com/datasets/{item}_{layer}/explore"
    if item and "Bradford" in (m.get("source") or "") or "bradford.gov.uk" in url:
        return f"https://spatialdata-cbmdc.hub.arcgis.com/datasets/{item}/explore" if item else url
    if item:
        return f"https://geoportal.statistics.gov.uk/datasets/{item}/explore"
    for key, page in OVERVIEW.items():
        if key in url:
            return page
    return url

def source_info(f):
    """Original title, link, and publication / last-updated dates for a boundary file."""
    m = json.load(open(f + ".meta.json")) if os.path.exists(f + ".meta.json") else {}
    item = m.get("arcgis_item")
    url = m.get("service_url") or ""
    if not item and "/FeatureServer" in url:                      # e.g. census boundaries: find the service's item id
        base = url.split("/FeatureServer")[0] + "/FeatureServer"
        if base not in pub_cache:
            try:
                pub_cache[base] = json.load(urllib.request.urlopen(base + "?f=json", timeout=60)).get("serviceItemId") or ""
            except Exception:
                pub_cache[base] = ""
        item = pub_cache[base]
    pub, upd = m.get("published", ""), ""
    if item:
        if item not in pub_cache:
            try:
                d = json.load(urllib.request.urlopen(f"https://www.arcgis.com/sharing/rest/content/items/{item}?f=json", timeout=60))
                ms = lambda v: datetime.datetime.utcfromtimestamp(v / 1000).strftime("%Y-%m-%d") if v else ""
                pub_cache[item] = [ms(d.get("created")), ms(d.get("modified"))]
            except Exception:
                pub_cache[item] = ["", ""]
        pub, upd = pub_cache[item]
    link = overview_link(item, url or m.get("source_url") or "", m)
    if not pub and m.get("downloaded"):
        upd = f"extract {m['downloaded']}"
    return dict(original_title=m.get("original_title") or m.get("geography", ""), source=m.get("source", ""),
                link=link, published=pub, updated=upd)

full = {}   # full-resolution (BNG) layers for the nesting calculation
rows = []
for L in LAYERS:
    f, vintage = latest(L["prefix"])
    if f is None:
        print("missing", L["id"]); continue
    g = gpd.read_file(f).to_crs(BNG)
    for col, ok in L.get("keep", {}).items():
        g = g[g[col].isin(ok)]
    if L.get("dedupe"):
        # several ODS site records (wards, units, A&E) share one hospital postcode: keep one point each,
        # named by the simplest record name (no brackets, shortest)
        k = L["dedupe"]
        g["_rank"] = g["name"].str.contains(r"\(").astype(int) * 1000 + g["name"].str.len()
        if "trust" in g.columns:
            n_sites = g.groupby(k)["name"].transform("size")
            g = g.assign(trust=g["trust"] + " · " + n_sites.astype(str) + " ODS site record(s)")
        g = g.sort_values("_rank").drop_duplicates(k)
    code = L.get("code") or pick(g.columns, "CODE", "CD")
    name = L.get("name", "") if "name" in L else pick(g.columns, "NAME", "NM")
    g["code"] = g[code].astype(str) if code else g.index.astype(str)
    g["name"] = g[name].astype(str) if name else L["label"]
    g["name"] = g["name"].str.replace(r"(\w)'S\b", r"\1's", regex=True)   # title-cased ODS names: St Luke'S -> St Luke's
    g["detail"] = g[L["detail"]].fillna("").astype(str) if L.get("detail") else ""
    g = g[["code", "name", "detail"] + L.get("extra", []) + ["geometry"]].copy()
    g = g[g.geometry.notna() & ~g.geometry.is_empty]
    if not L.get("points"):
        g["geometry"] = g.geometry.buffer(0)
    # district = the district containing each feature's interior point ("several" if it spans >1)
    pt = g.copy(); pt["geometry"] = g.geometry.representative_point()
    j = gpd.sjoin(pt, districts[["district", "geometry"]], how="left", predicate="within")
    g["district"] = j.groupby(level=0)["district"].first().reindex(g.index).fillna("Outside West Yorkshire")
    if not L.get("points"):
        # shrink by 100 m first so units that only touch a neighbouring district along a shared edge
        # (generalised boundaries differ slightly) are not listed under it
        inner = g[["geometry"]].copy(); inner["geometry"] = inner.geometry.buffer(-100)
        inner = inner[~inner.geometry.is_empty]
        span = gpd.sjoin(inner, districts[["district", "geometry"]], how="left", predicate="intersects")
        n = span.groupby(level=0)["district"].nunique()
        big = n[n > 1].index
        # a unit spanning several districts is listed under each (so it shows whichever district is picked)
        g.loc[big, "district"] = span.loc[big].groupby(level=0)["district"].apply(lambda s: "|".join(sorted(set(s.dropna()))))
        full[L["id"]] = g[["code", "name", "geometry"]].copy()
        beyond = int((g.geometry.difference(WY_MASK).area > 0.05 * g.geometry.area).sum())
        area_km2 = g.geometry.intersection(WY_MASK).area.sum() / 1e6
    else:
        beyond, area_km2 = 0, 0
    w = g.copy()
    lp = g.geometry.representative_point().to_crs(4326)            # label / hover anchor
    w["label_lon"], w["label_lat"] = lp.x.round(5), lp.y.round(5)
    if L["tol"]:
        w["geometry"] = w.geometry.simplify(L["tol"], preserve_topology=True)
    w.to_crs(4326).to_file(os.path.join(OUT, f"{L['id']}.geojson"), driver="GeoJSON",
                           COORDINATE_PRECISION=5)
    rows.append(dict(id=L["id"], group=L["group"], label=L["label"], vintage=vintage, **source_info(f),
                     source_file=os.path.relpath(f, SRC), note=L.get("note", ""),
                     points=bool(L.get("points")), units=len(g),
                     units_beyond_wy=beyond, area_in_wy_km2=round(area_km2, 1)))
    print(f"{L['id']:8s} {vintage:9s} {len(g):6d} units  {os.path.basename(f)}")

json.dump(pub_cache, open(PUB_CACHE, "w"), indent=1)
layers = pd.DataFrame(rows)
layers.to_csv(os.path.join(OUT, "layers.csv"), index=False)
pd.DataFrame([dict(chain=k, layers="|".join(v)) for k, v in CHAINS.items()]).to_csv(
    os.path.join(OUT, "chains.csv"), index=False)

import sys
if "--no-nesting" in sys.argv and os.path.exists(os.path.join(OUT, "nesting.csv")):
    print("nesting skipped (--no-nesting); kept existing nesting.csv"); sys.exit(0)

# ---- Nesting: for each unit of A, the share of its (West Yorkshire) area inside the B unit it overlaps most.
# A "nests" in B when that share is >= 95% (BGC boundaries are generalised separately, so allow slivers).
NEST_LAYERS = [l for l in layers.loc[~layers["points"], "id"] if l not in ("caz", "smoke", "fhub")]
clip = {k: gpd.clip(v, WY_MASK) for k, v in full.items() if k in NEST_LAYERS}
for k in clip:
    clip[k] = clip[k][clip[k].area > 1000].reset_index(drop=True)
    clip[k]["aid"] = clip[k].index
out = []
for a in NEST_LAYERS:
    A = clip[a]
    for b in NEST_LAYERS:
        if a == b:
            continue
        B = clip[b][["geometry"]].copy(); B["bid"] = B.index
        ov = gpd.overlay(A[["aid", "geometry"]], B, how="intersection", keep_geom_type=True)
        ov["share"] = ov.area / ov["aid"].map(A.area)
        best = ov.groupby("aid")["share"].max().reindex(A["aid"]).fillna(0)
        out.append(dict(a=a, b=b, units_a=len(A), units_b=len(B),
                        pct_nested=round(100 * (best >= 0.95).mean(), 1),
                        median_best_fit=round(100 * best.median(), 1)))
    print("nesting", a)
pd.DataFrame(out).to_csv(os.path.join(OUT, "nesting.csv"), index=False)
print("done ->", OUT)
