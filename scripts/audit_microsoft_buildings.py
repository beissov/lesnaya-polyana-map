#!/usr/bin/env python3
"""Compare Microsoft Global ML building footprints with the map's OSM buildings.

This creates review candidates only. It never edits index.html or imports candidates
into the production map automatically.
"""
import csv, gzip, io, json, math, os, re, sys, urllib.request
import numpy as np
from pathlib import Path

from shapely.geometry import shape, box
from shapely.ops import transform

ROOT = Path(".")
INDEX_URL = "https://bfppub.blob.core.windows.net/%24web/2026-11-12/dataset-links.csv"
BBOX = (71.360, 50.994, 71.386, 51.012)  # west, south, east, north
MAP_FILE = ROOT / "index.html"
OUT = ROOT / "review"
OUT.mkdir(exist_ok=True)

def tile_xy(lon, lat, z=9):
    n = 1 << z
    lat = max(-85.05112878, min(85.05112878, lat))
    s = math.sin(math.radians(lat))
    x = min(n-1, max(0, math.floor((lon+180)/360*n)))
    y = min(n-1, max(0, math.floor((0.5-math.log((1+s)/(1-s))/(4*math.pi))*n)))
    return x, y

def quadkey(x, y, z=9):
    out = []
    for i in range(z, 0, -1):
        mask = 1 << (i-1)
        out.append(str((1 if x & mask else 0) + (2 if y & mask else 0)))
    return "".join(out)

def keys_for_bbox(bbox):
    w,s,e,n = bbox
    x0,y0=tile_xy(w,n); x1,y1=tile_xy(e,s)
    return {quadkey(x,y) for x in range(x0,x1+1) for y in range(y0,y1+1)}

def load_osm_buildings():
    html = MAP_FILE.read_text(encoding="utf-8")
    m = re.search(r"const DATA=(\{.*?\});\s*const canvas=", html, re.S)
    if not m:
        raise RuntimeError("Cannot find embedded DATA object in index.html")
    data = json.loads(m.group(1))
    feats=[]
    for f in data["features"]:
        if f.get("type") != "building":
            continue
        coords=f.get("coords") or []
        if len(coords)<4:
            continue
        try:
            polygons=f.get("polygons")
            geometry=({"type":"MultiPolygon","coordinates":polygons}
                      if polygons else {"type":"Polygon","coordinates":[coords]})
            g=shape(geometry)
            if g.is_valid and not g.is_empty:
                feats.append((f,g))
        except Exception:
            pass
    return data, feats

def as_feature(obj):
    if obj.get("type") == "Feature":
        return obj
    if "geometry" in obj:
        return {"type":"Feature","geometry":obj["geometry"],"properties":obj.get("properties",{})}
    if obj.get("type") in ("Polygon","MultiPolygon"):
        return {"type":"Feature","geometry":obj,"properties":{}}
    return None

def main():
    data, osm = load_osm_buildings()
    west,south,east,north=BBOX
    area=box(west,south,east,north)
    keys=keys_for_bbox(BBOX)
    osm_footprints=sum(len(f.get("polygons") or [[f.get("coords",[])]]) for f,_ in osm)
    osm_relations=sum(1 for f,_ in osm if f.get("osm_type")=="relation")
    print(f"Map buildings: {len(osm)} objects / {osm_footprints} footprint parts / {osm_relations} relations; bbox: {BBOX}; Microsoft quadkeys: {sorted(keys)}")
    req=urllib.request.Request(INDEX_URL,headers={"User-Agent":"LesnayaPolyanaMapDataAudit/1.0"})
    with urllib.request.urlopen(req,timeout=90) as r:
        raw=r.read().decode("utf-8-sig")
    rows=[r for r in csv.DictReader(io.StringIO(raw)) if r.get("QuadKey") in keys]
    print("Index rows touching bbox:",len(rows))
    if not rows:
        (OUT/"microsoft_audit.json").write_text(json.dumps({
            "status":"NO_MICROSOFT_TILE_COVERAGE","quadkeys":sorted(keys),"index_url":INDEX_URL,
            "osm_buildings":len(osm),"osm_footprint_parts":osm_footprints,"osm_relation_buildings":osm_relations,"bbox":BBOX
        },ensure_ascii=False,indent=2))
        return 0
    total_bytes=sum(int(float(re.match(r"\s*([\d.]+)",r["Size"]).group(1))*
                     (1024**({"B":0,"KB":1,"MB":2,"GB":3}[re.search(r"(GB|MB|KB|B)\s*$",r["Size"]).group(1)]))) for r in rows)
    print("Regions:",[r["Location"] for r in rows],"download bytes:",total_bytes)
    if total_bytes > 900*1024*1024:
        raise RuntimeError(f"Safety stop: selected source files total {total_bytes/1024/1024:.1f} MB (>900 MB)")
    osm_m=111320.0
    # Approximate local metre projection, adequate for small-area duplicate screening.
    def to_m(x,y,z=None):
        return ((np.asarray(x)-(west+east)/2)*osm_m*math.cos(math.radians((south+north)/2)),
                (np.asarray(y)-(south+north)/2)*osm_m)
    osm_metric=[(f,transform(to_m,g)) for f,g in osm]
    candidates=[]; scanned=0; malformed=0; inside=0
    for row in rows:
        url=row["Url"]
        print("Downloading:",row["Location"],row["QuadKey"],row["Size"])
        rq=urllib.request.Request(url,headers={"User-Agent":"LesnayaPolyanaMapDataAudit/1.0"})
        with urllib.request.urlopen(rq,timeout=180) as response:
            payload=response.read()
        with gzip.GzipFile(fileobj=io.BytesIO(payload)) as gz:
            for line in io.TextIOWrapper(gz,encoding="utf-8"):
                if not line.strip(): continue
                scanned+=1
                try:
                    obj=json.loads(line)
                    feat=as_feature(obj)
                    if not feat or not feat.get("geometry"): continue
                    geom=shape(feat["geometry"])
                    if geom.is_empty or not geom.is_valid: continue
                    if not area.intersects(geom): continue
                    # Retain buildings whose centroid is in the target area.
                    if not area.covers(geom.representative_point()): continue
                    inside+=1
                    gm=transform(to_m,geom)
                    # Candidate only if no OSM building lies within 2.5 m or overlaps it.
                    duplicate=False
                    for _,og in osm_metric:
                        if gm.intersects(og.buffer(2.5)):
                            duplicate=True; break
                    if duplicate: continue
                    props=feat.get("properties") or {}
                    candidates.append({
                        "type":"Feature","geometry":feat["geometry"],
                        "properties":{"source":"Microsoft Global ML Building Footprints",
                          "release":"2026-11-12","region":row["Location"],"quadkey":row["QuadKey"],
                          "height":props.get("height"),"confidence":props.get("confidence"),
                          "review_status":"UNVERIFIED_CANDIDATE"}
                    })
                except Exception:
                    malformed+=1
    fc={"type":"FeatureCollection","name":"Microsoft_unmatched_building_candidates","features":candidates}
    (OUT/"microsoft_building_candidates.geojson").write_text(json.dumps(fc,ensure_ascii=False,separators=(",",":")))
    summary={
      "status":"COMPLETED_CANDIDATES_REQUIRE_VISUAL_REVIEW",
      "source":"Microsoft Global ML Building Footprints",
      "release":"2026-11-12","index_url":INDEX_URL,
      "bbox":{"west":west,"south":south,"east":east,"north":north},
      "quadkeys":sorted(keys),"source_regions":[r["Location"] for r in rows],
      "source_files":len(rows),"download_bytes":total_bytes,
      "osm_buildings":len(osm),"osm_footprint_parts":osm_footprints,"osm_relation_buildings":osm_relations,"microsoft_records_scanned":scanned,
      "microsoft_buildings_in_bbox":inside,"malformed_records":malformed,
      "unmatched_candidates":len(candidates),
      "warning":"Candidates are not authoritative truth. Review against imagery and positional alignment before adding to index.html."
    }
    (OUT/"microsoft_audit.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2))
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    return 0

if __name__=="__main__":
    try: sys.exit(main())
    except Exception as e:
        print("AUDIT FAILED:",repr(e),file=sys.stderr); sys.exit(1)

# Trigger audit workflow after its first registration on the default branch.
