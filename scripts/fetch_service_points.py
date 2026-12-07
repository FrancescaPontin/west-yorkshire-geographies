"""Download GP practice and hospital locations for West Yorkshire (+ Craven) as GeoJSON points.

Sources
- NHS England Organisation Data Service (ODS) ORD API (open data, OGL):
    GP practices = active prescribing cost centres (RO177) with the GP PRACTICE role (RO76)
    Hospitals    = active NHS trust sites (RO198) of the West Yorkshire trusts whose name contains
                   HOSPITAL or INFIRMARY
- ONS National Statistics Postcode Lookup (NSPL, Aug 2026, hosted table) to geocode postcodes.

- Pharmacies (RO182), NHS dental practices (RO110), GP branch surgeries (RO96), care homes (RO269):
  active ODS organisations with that primary role, searched by postcode district
- Urgent care: ODS walk-in centres (RO87) plus West Yorkshire trust sites named urgent treatment /
  urgent care / walk-in / minor injuries
- Police stations: data.police.uk neighbourhood "locations" for West Yorkshire Police (open, OGL)

Kept if the postcode is in a West Yorkshire LAD, or in Sub-ICB 36J (Bradford District & Craven,
which takes in Craven). Output goes next to the schools layer in
<BOUNDARY_DIR>/05_points/, then run make_geography_layers.py.
"""
import datetime, json, os, sys, time, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.environ.get("BOUNDARY_DIR", os.path.join(HERE, "boundary_data", "west_yorkshire_boundaries")), "05_points")
ORD = "https://directory.spineservices.nhs.uk/ORD/2-0-0/organisations"
NSPL = ("https://services1.arcgis.com/ESMARspQHYMw9BZ9/arcgis/rest/services/"
        "National_Statistics_Postcode_Lookup_(August_2026)_for_the_United_Kingdom_(Hosted_Table)/FeatureServer/0")
WY = {"E08000032": "Bradford", "E08000033": "Calderdale", "E08000034": "Kirklees",
      "E08000035": "Leeds", "E08000036": "Wakefield"}
SICBL_BDC = "E38000232"                       # NHS West Yorkshire ICB - 36J (Bradford District & Craven)
# ODS needs at least a postcode district (e.g. "BD1"); matching is by prefix so "BD1" also returns BD10-BD19
GP_POSTCODE_AREAS = ([f"BD{i}" for i in range(1, 10)] + [f"LS{i}" for i in range(1, 10)] +
                     [f"HX{i}" for i in range(1, 8)] + [f"HD{i}" for i in range(1, 10)] +
                     [f"WF{i}" for i in range(1, 10)] + ["OL13", "OL14", "S36", "S71", "S72", "S75"])
TRUSTS = {"RAE": "Bradford Teaching Hospitals NHS FT", "RCF": "Airedale NHS FT",
          "RWY": "Calderdale and Huddersfield NHS FT", "RR8": "Leeds Teaching Hospitals NHS Trust",
          "RXF": "Mid Yorkshire Teaching NHS Trust", "TAD": "Bradford District Care NHS FT",
          "RGD": "Leeds and York Partnership NHS FT", "RXG": "South West Yorkshire Partnership NHS FT",
          "RY6": "Leeds Community Healthcare NHS Trust"}
TODAY = datetime.date.today()


def get(url, tries=5):
    for t in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url), timeout=120) as r:
                return json.load(r)
        except Exception:
            if t == tries - 1:
                raise
            time.sleep(2 * (t + 1))


def ord_all(params):
    out, off = [], 0
    while True:
        q = {**params, "Limit": 1000, **({"Offset": off} if off else {})}   # API rejects Offset=0
        d = get(ORD + "?" + urllib.parse.urlencode(q))
        orgs = d.get("Organisations", [])
        out += orgs
        if len(orgs) < 1000:
            return out
        off += 1000


def geocode(postcodes):
    res = {}
    pcs = sorted({p.strip().upper() for p in postcodes if p})
    for k in range(0, len(pcs), 150):
        chunk = pcs[k:k + 150]
        where = "pcds IN (" + ",".join("'" + p.replace("'", "") + "'" for p in chunk) + ")"
        body = urllib.parse.urlencode({"where": where, "f": "json",
                                       "outFields": "pcds,lat,long,lad26cd,sicbl26cd,lsoa21cd,wd26cd"}).encode()
        for t in range(5):                                                                 # POST: long IN lists
            try:
                d = json.load(urllib.request.urlopen(NSPL + "/query", data=body, timeout=120)); break
            except Exception:
                if t == 4:
                    raise
                time.sleep(3 * (t + 1))
        for f in d.get("features", []):
            a = f["attributes"]
            res[a["pcds"]] = a
    return res


def keep(a):
    return a and (a["lad26cd"] in WY or a["sicbl26cd"] == SICBL_BDC)


def write(name, feats, meta):
    os.makedirs(OUT, exist_ok=True)
    fn = f"{name}_westyorks_{TODAY:%Y%m%d}.geojson"
    p = os.path.join(OUT, fn)
    json.dump({"type": "FeatureCollection", "features": feats}, open(p, "w"), separators=(",", ":"))
    meta.update(file=f"05_points/{fn}", features=len(feats), size_mb=round(os.path.getsize(p) / 1e6, 2),
                downloaded=str(TODAY), columns=list(feats[0]["properties"]) if feats else [])
    json.dump(meta, open(p + ".meta.json", "w"))
    print("wrote", fn, len(feats))


def point(org, a, extra):
    props = {"code": org["OrgId"], "name": org["Name"].title(), "postcode": a["pcds"],
             "lad26cd": a["lad26cd"], "district": WY.get(a["lad26cd"], "Craven (N Yorks)"),
             "lsoa21cd": a["lsoa21cd"], "wd26cd": a["wd26cd"], **extra}
    return {"type": "Feature", "properties": props,
            "geometry": {"type": "Point", "coordinates": [round(float(a["long"]), 6), round(float(a["lat"]), 6)]}}


# ---- Other ODS registers, searched by postcode district
def by_role(role, key="PrimaryRoleId"):
    orgs = {}
    for area in GP_POSTCODE_AREAS:
        for o in ord_all({key: role, "Status": "Active", "PostCode": area}):
            orgs[o["OrgId"]] = o
    return list(orgs.values())


def done(name):
    """True if today's file already holds features (lets a re-run after a network error skip it)."""
    p = os.path.join(OUT, f"{name}_westyorks_{TODAY:%Y%m%d}.geojson")
    return "--refresh" not in sys.argv and os.path.exists(p) and os.path.getsize(p) > 100


def save_orgs(name, orgs, typ, geography, query, note, extra=lambda o: {},
              source="NHS England Organisation Data Service (ORD API); geocoded with ONS NSPL Aug 2026", url=ORD):
    if done(name):
        print("kept", name); return
    orgs = orgs() if callable(orgs) else orgs
    geo = geocode([o["PostCode"] for o in orgs])
    feats = [point(o, geo.get(o["PostCode"].upper()), {"type": typ, **extra(o)})
             for o in orgs if keep(geo.get(o["PostCode"].upper()))]
    write(name, feats, dict(geography=geography, vintage=f"as at {TODAY}", original_title=query,
                            source=source, service_url=url, coverage="West Yorkshire + Craven (Sub-ICB 36J)", note=note))


# ---- GP practices
if not done("gp_practices"):
    gps = {}
    for area in GP_POSTCODE_AREAS:
        for o in ord_all({"PrimaryRoleId": "RO177", "NonPrimaryRoleId": "RO76", "Status": "Active", "PostCode": area}):
            gps[o["OrgId"]] = o
    geo = geocode([o["PostCode"] for o in gps.values()])
    feats = [point(o, geo.get(o["PostCode"].upper()), {"type": "GP practice"})
             for o in gps.values() if keep(geo.get(o["PostCode"].upper()))]
    write("gp_practices", feats, dict(
        geography="GP practices (active, ODS role RO76 GP PRACTICE)", vintage=f"ODS ORD API as at {TODAY}",
        original_title="ODS ORD API organisations?PrimaryRoleId=RO177&NonPrimaryRoleId=RO76&Status=Active",
        source="NHS England Organisation Data Service (ORD API); geocoded with ONS NSPL Aug 2026",
        service_url=ORD, coverage="West Yorkshire + Craven (Sub-ICB 36J)",
        note="Point = practice main-site postcode centroid (NSPL). Branch surgeries are not included."))

# ---- Hospitals
# NHS sites come from ERIC 2024/25 (NHS England estates return): it gives the OWNING trust, the trust
# type (the classification explained at bennett.ox.ac.uk/blog/2026/04/understanding-nhs-trust-types)
# and the site type. (ODS trust-site relationships also list services a trust runs inside another
# trust's hospital, so they can't say whose hospital it is.) Independent-sector hospitals come from ODS.
ERIC_URL = "https://files.digital.nhs.uk/AA/2375EE/ERIC%20-%202024_25%20-%20Site%20data.csv"
HOSP_SITE_TYPES = {"General acute hospital", "Specialist hospital (acute only)", "Mixed service hospital",
                   "Community hospital (with inpatient beds)", "Mental Health (including Specialist services)",
                   "Mental Health and Learning Disabilities", "Learning Disabilities", "Other inpatient"}
BROAD = {"ACUTE": "Acute", "MENTAL HEALTH": "Mental health & learning disability",
         "CARE TRUST": "Mental health & learning disability", "COMMUNITY": "Community"}
# Emergency role of each site (West Yorkshire Major Trauma Network; type 1 = 24/7 consultant-led A&E).
# Sources and dates: see EMERGENCY_SOURCES; check these when trusts reconfigure services.
EMERGENCY = {   # ERIC site code -> role shown in hover, short map label
    "RR801": dict(role="Major trauma centre (adult and children's) · type 1 A&E (adult and children's EDs)", label="MTC"),
    "RAE01": dict(role="Trauma unit · type 1 A&E", label="TU"),
    "RCF22": dict(role="Trauma unit · type 1 A&E · co-located urgent treatment centre", label="TU"),
    "RWY01": dict(role="Trauma unit · type 1 A&E", label="TU"),
    "RXF05": dict(role="Trauma unit · type 1 A&E", label="TU"),
    "RR813": dict(role="Type 1 A&E (adults 16+ only; children go to LGI)", label="A&E"),
    "RWY02": dict(role="Type 1 A&E", label="A&E"),
    "RXF10": dict(role="24/7 consultant-led A&E (highest-acuity patients go to Pinderfields)", label="A&E"),
    "RXF03": dict(role="Urgent treatment centre (24/7); no A&E since 2018", label="UTC"),
    "RR807": dict(role="Urgent treatment centre (8am-11pm)", label="UTC"),
}
EMERGENCY_SOURCES = [   # checked Dec 2026
    "https://www.leedsth.nhs.uk/services/leeds-major-trauma-centre/",
    "https://digitalpatientinformationhub.bradfordhospitals.nhs.uk/leaflets/the-trauma-unit/",
    "https://www.togetherwe-can.com/accident-and-emergency-e-departments/",
    "https://www.togetherwe-can.com/urgent-treatment-centres/",
    "https://www.midyorks.nhs.uk/accident-and-emergency",
    "https://future.cht.nhs.uk/home",
]

if not done("hospitals"):
    import csv, io
    src = os.path.join(OUT, "_source"); os.makedirs(src, exist_ok=True)
    eric_csv = os.path.join(src, "eric_2024_25_site_data.csv")
    if not os.path.exists(eric_csv):
        urllib.request.urlretrieve(ERIC_URL, eric_csv)
    eric = list(csv.DictReader(open(eric_csv, encoding="latin-1")))
    nhs = [r for r in eric if r["Trust Code"] in TRUSTS and
           (r["Site Type"] in HOSP_SITE_TYPES or any(w in r["Site Name"].upper() for w in ("HOSPITAL", "INFIRMARY")))
           and r["Site Type"] not in ("Unoccupied", "Support Facility")]
    indep = [o for o in by_role("RO176") if "HOSPITAL" in o["Name"].upper()]
    geo = geocode([r["Post Code"] for r in nhs] + [o["PostCode"] for o in indep])
    feats = []
    for r in nhs:
        a = geo.get(r["Post Code"].strip().upper())
        if not keep(a):
            continue
        tt = r["Trust Type"]
        broad = next(v for k, v in BROAD.items() if tt.startswith(k))
        em = EMERGENCY.get(r["Site Code"], {})
        org = dict(OrgId=r["Site Code"], Name=r["Site Name"])
        feats.append(point(org, a, {"type": "NHS hospital site", "trust_code": r["Trust Code"], "trust": TRUSTS[r["Trust Code"]],
                                    "trust_type": tt.title().replace("And", "and"), "category": broad,
                                    "site_type": r["Site Type"], "emergency": em.get("role", ""), "label": em.get("label", "")}))
    # independent records at an NHS site's postcode are services run inside NHS hospitals: drop them;
    # several records for one independent hospital share a postcode: keep the shortest name
    nhs_pcs = {r["Post Code"].strip().upper() for r in nhs}
    best = {}
    for o in indep:
        pc = o["PostCode"].upper()
        if pc not in nhs_pcs and (pc not in best or len(o["Name"]) < len(best[pc]["Name"])):
            best[pc] = o
    for o in best.values():
        a = geo.get(o["PostCode"].upper())
        if keep(a):
            feats.append(point(o, a, {"type": "Independent hospital", "trust_code": "", "trust": "Independent sector",
                                      "trust_type": "Independent sector", "category": "Independent sector",
                                      "site_type": "Independent sector hospital", "emergency": "", "label": ""}))
    write("hospitals", feats, dict(
        geography="Hospital sites: NHS trust inpatient / hospital sites (ERIC 2024/25) + independent hospitals (ODS RO176)",
        vintage=f"ERIC 2024/25; ODS as at {TODAY}", original_title="ERIC - 2024_25 - Site data.csv; ODS RO176 named HOSPITAL",
        source="NHS England ERIC 2024/25 site data (trust type, site type); NHS ODS; geocoded with ONS NSPL Aug 2026",
        service_url=ERIC_URL, coverage="West Yorkshire + Craven", trusts=TRUSTS,
        emergency_sources=EMERGENCY_SOURCES,
        note="Trust type is the ERIC classification. Emergency role (major trauma centre / trauma unit / type 1 A&E) added by hand from the sources listed."))


save_orgs("pharmacies", lambda: by_role("RO182"), "Pharmacy", "Community pharmacies (active, ODS role RO182 PHARMACY)",
          "organisations?PrimaryRoleId=RO182&Status=Active", "Point = postcode centroid (NSPL).")
save_orgs("dental_practices", lambda: by_role("RO110"), "NHS dental practice",
          "NHS dental practices (active, ODS role RO110 GENERAL DENTAL PRACTICE)",
          "organisations?PrimaryRoleId=RO110&Status=Active",
          "NHS (GDS) contracts only; private-only dental practices are not included. Point = postcode centroid.")
save_orgs("gp_branch_surgeries", lambda: by_role("RO96"), "GP branch surgery", "GP branch surgeries (active, ODS role RO96 BRANCH SURGERY)",
          "organisations?PrimaryRoleId=RO96&Status=Active", "Point = postcode centroid (NSPL).")
save_orgs("care_homes", lambda: by_role("RO269", "NonPrimaryRoleId"), "Care home", "Care homes (active, ODS role RO269 CARE HOME)",
          "organisations?NonPrimaryRoleId=RO269&Status=Active",
          "ODS care home records (sourced from CQC registrations); no bed numbers or ratings. Point = postcode centroid.")

# ---- Urgent care: walk-in centres + trust sites named as urgent / walk-in / minor injury services
uc = {o["OrgId"]: o for o in by_role("RO87", "NonPrimaryRoleId")}
for t in TRUSTS:
    for o in ord_all({"RelTypeId": "RE6", "TargetOrgId": t, "RelStatus": "active"}):
        n = o["Name"].upper()
        if o.get("Status") == "Active" and any(w in n for w in ("URGENT TREATMENT", "URGENT CARE", "WALK IN", "WALK-IN", "MINOR INJUR")):
            uc[o["OrgId"]] = o
save_orgs("urgent_care", list(uc.values()), "Urgent care / walk-in",
          "Urgent treatment centres, walk-in centres and minor injury units (ODS RO87 + named trust sites)",
          "organisations?PrimaryRoleId=RO87 + trust sites named urgent/walk-in/minor injuries",
          "Emergency departments are on the hospitals layer. Point = postcode centroid.")

# ---- Police stations (data.police.uk neighbourhood locations; no coordinates, so geocoded by postcode)
POL = "https://data.police.uk/api/west-yorkshire"
stations = {}
for nb in get(POL + "/neighbourhoods"):
    for loc in get(f"{POL}/{nb['id']}").get("locations") or []:
        pc = (loc.get("postcode") or "").strip().upper()
        if pc:
            stations.setdefault(pc, dict(OrgId=pc, Name=(loc.get("name") or nb["name"]), PostCode=pc,
                                         address=loc.get("address") or "", nb=nb["name"], kind=loc.get("type") or ""))
save_orgs("police_stations", list(stations.values()), "Police station",
          "West Yorkshire Police station / contact locations (data.police.uk neighbourhood locations)",
          "data.police.uk/api/west-yorkshire/<neighbourhood> locations",
          "One point per postcode; locations as published per neighbourhood team, not a full estate list.",
          extra=lambda o: {"address": o["address"], "neighbourhood": o["nb"], "location_type": o["kind"]},
          source="data.police.uk neighbourhood locations (OGL); geocoded with ONS NSPL Aug 2026",
          url="https://data.police.uk/api/west-yorkshire/neighbourhoods")
