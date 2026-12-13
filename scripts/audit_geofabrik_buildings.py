#!/usr/bin/env python3
"""Compare current map buildings with a fresh Geofabrik Kazakhstan OSM extract."""
import json, math, re, sys
from pathlib import Path
import numpy as np
from shapely.geometry import shape, box
from shapely.ops import transform

BBOX=(71.360,50.994,71.386,51.012)
WEST,SOUTH,EAST,NORTH=BBOX
ROOT=Path(".")
REPORT=ROOT/"review"/"geofabrik_building_audit.json"
OUT=ROOT/"review"/"geofabrik_building_candidates.geojson"
EXPORTED=ROOT/"review"/"geofabrik_buildings.geojson"
PBF=ROOT/"review"/"kazakhstan_bbox_buildings.osm.pbf"

def to_m(x,y,z=None):
    return ((np.asarray(x)-(WEST+EAST)/2)*111320.0*math.cos(math.radians((SOUTH+NORTH)/2)),
            (np.asarray(y)-(SOUTH+NORTH)/2)*111320.0)

def load_current(area):
    html=(ROOT/"index.html").read_text(encoding="utf-8")
    m=re.search(r"const DATA=(\{.*?\});\s*const canvas=",html,re.S)
    if not m: raise RuntimeError("Embedded map DATA object not found")
    data=json.loads(m.group(1))
    out=[]
    ids=set()
    total=0
    outside=0
    for f in data["features"]:
        if f.get("type")!="building" or len(f.get("coords",[]))<4: continue
        polygon_parts=f.get("polygons") or [[f["coords"]]]
        geometries=[]
        for polygon in polygon_parts:
            try:
                geometries.append(shape({"type":"Polygon","coordinates":polygon}))
            except Exception:
                continue
        if geometries and all(g.is_valid and not g.is_empty for g in geometries):
            total+=1
            if any(area.covers(g.representative_point()) for g in geometries):
                out.extend(geometries)
                if f.get("id"): ids.add(str(f["id"]))
            else:
                outside+=1
    return out, ids, total, outside

def main():
    if not EXPORTED.exists(): raise RuntimeError(f"Missing {EXPORTED}; run osmium export first")
    raw=json.loads(EXPORTED.read_text(encoding="utf-8"))
    features=raw.get("features",[])
    raw_property_keys=sorted({k for f in features[:10] for k in (f.get("properties") or {}).keys()})
    area=box(WEST,SOUTH,EAST,NORTH)
    current,current_ids,current_total,current_outside=load_current(area)
    current_m=[transform(to_m,g) for g in current]
    seen=[]; malformed=0
    for f in features:
        props=f.get("properties") or {}
        if not props.get("building"): continue
        try:
            geom=shape(f["geometry"])
            if geom.is_empty or geom.geom_type not in ("Polygon","MultiPolygon"): continue
            if not area.covers(geom.representative_point()): continue
            if not geom.is_valid: geom=geom.buffer(0)
            if geom.is_empty: continue
            seen.append((f,geom,transform(to_m,geom)))
        except Exception:
            malformed+=1
    candidates=[]
    matched_by_id=0; matched_by_geometry=0; fresh_ids=set()
    for f,g,gm in seen:
        props=f.get("properties") or {}
        osm_type=props.get("@type")
        osm_raw_id=props.get("@id")
        osm_prefix={"way":"w","relation":"r","node":"n"}.get(osm_type,"")
        osm_id=(osm_prefix+str(osm_raw_id)) if osm_prefix and osm_raw_id is not None else None
        if osm_id: fresh_ids.add(osm_id)
        if osm_id and osm_id in current_ids:
            matched_by_id+=1
            continue
        if any(gm.intersects(old.buffer(2.5)) for old in current_m):
            matched_by_geometry+=1
            continue
        candidates.append({"type":"Feature","geometry":g.__geo_interface__,"properties":{
            "source":"Geofabrik Kazakhstan daily OSM extract",
            "source_license":"ODbL 1.0",
            "review_status":"UNVERIFIED_CANDIDATE",
            "osm_id":osm_id,
            "building":props.get("building"),
            "addr:housenumber":props.get("addr:housenumber"),
            "addr:street":props.get("addr:street")
        }})
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps({"type":"FeatureCollection","name":"geofabrik_unmatched_building_candidates","features":candidates},ensure_ascii=False,separators=(",",":")))
    report={
      "status":"COMPLETED_REQUIRES_REVIEW",
      "source":"Geofabrik daily Kazakhstan OpenStreetMap PBF",
      "bbox":{"west":WEST,"south":SOUTH,"east":EAST,"north":NORTH},
      "current_map_osm_buildings_total":current_total,
      "current_map_buildings_in_bbox":current_total-current_outside,
      "current_map_footprint_parts_in_bbox":len(current),
      "current_map_buildings_outside_bbox":current_outside,
      "geofabrik_building_objects_in_bbox":len(seen),
      "geofabrik_footprint_parts_in_bbox":sum(len(g.geoms) if g.geom_type=="MultiPolygon" else 1 for _,g,_ in seen),
      "geofabrik_export_property_keys_sample":raw_property_keys,
      "geofabrik_osm_ids_available":len(fresh_ids),
      "current_map_osm_ids":len(current_ids),
"current_map_relation_buildings":sum(1 for osm_id in current_ids if osm_id.startswith("r")),
      "matched_by_same_osm_id":matched_by_id,
      "matched_by_geometry_with_2_5m_buffer":matched_by_geometry,
      "current_map_ids_missing_from_latest_extract":sorted(current_ids-fresh_ids),
      "unmatched_candidates":len(candidates),
      "unmatched_relation_candidates":sum(1 for f in candidates if f["properties"].get("osm_id","").startswith("r")),
      "unmatched_way_candidates":sum(1 for f in candidates if f["properties"].get("osm_id","").startswith("w")),
      "malformed_or_skipped":malformed,
      "candidate_geojson":str(OUT),
      "license":"Open Database License (ODbL) 1.0",
      "warning":"Candidates are not automatically accepted; inspect for source/version differences and geometry errors before import."
    }
    REPORT.write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps(report,ensure_ascii=False,indent=2))

if __name__=="__main__":
    try: main()
    except Exception as e:
        print("GEOfABRIK AUDIT FAILED:",repr(e),file=sys.stderr); sys.exit(1)
