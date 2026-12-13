#!/usr/bin/env python3
"""Read-only comparison of embedded roads/POIs against fresh Geofabrik OSM."""
import json, math, re, sys
from pathlib import Path
import numpy as np
from shapely.geometry import shape, box, Point, LineString, MultiLineString
from shapely.ops import transform

WEST,SOUTH,EAST,NORTH=71.360,50.994,71.386,51.012
ROOT=Path("."); EXPORTED=ROOT/"review"/"geofabrik_context.geojson"
REPORT=ROOT/"review"/"geofabrik_context_audit.json"
ROADS_OUT=ROOT/"review"/"geofabrik_unmatched_roads.geojson"
POIS_OUT=ROOT/"review"/"geofabrik_unmatched_pois.geojson"
def metric(x,y,z=None):
    return ((np.asarray(x)-(WEST+EAST)/2)*111320*math.cos(math.radians((SOUTH+NORTH)/2)),
            (np.asarray(y)-(SOUTH+NORTH)/2)*111320)
def source_id(props):
    typ=props.get("@type"); raw=props.get("@id")
    return ({"way":"w","relation":"r","node":"n"}.get(typ,"")+str(raw)) if typ and raw is not None else None
def main():
    if not EXPORTED.exists(): raise RuntimeError(f"Missing {EXPORTED}")
    html=(ROOT/"index.html").read_text(encoding="utf-8")
    m=re.search(r"const DATA=(\{.*?\});\s*const canvas=",html,re.S)
    if not m: raise RuntimeError("Embedded map DATA not found")
    data=json.loads(m.group(1)); area=box(WEST,SOUTH,EAST,NORTH)
    current_roads=[f for f in data["features"] if f.get("type")=="road"]
    current_pois=[f for f in data["features"] if f.get("type")=="poi"]
    road_ids={f["id"] for f in current_roads if re.match(r"^[wrn]\d+$",f.get("id",""))}
    road_lines=[]
    for f in current_roads:
        try:
            line=LineString(f["coords"])
            if line.is_valid and not line.is_empty: road_lines.append(transform(metric,line))
        except Exception: pass
    poi_points=[]
    for f in current_pois:
        try:
            p=Point(f["coords"][0]); poi_points.append(transform(metric,p))
        except Exception: pass
    raw=json.loads(EXPORTED.read_text(encoding="utf-8")); roads=[]; pois=[]; malformed=0
    poi_keys={"amenity","shop","tourism","leisure","office","healthcare","public_transport","education","emergency","craft","railway"}
    for feat in raw.get("features",[]):
        props=feat.get("properties") or {}
        try:
            geom=shape(feat["geometry"])
            if geom.is_empty or not area.intersects(geom): continue
            sid=source_id(props)
            if props.get("highway") and geom.geom_type in ("LineString","MultiLineString"):
                roads.append((sid,props,geom,transform(metric,geom)))
            elif any(props.get(k) for k in poi_keys) and geom.geom_type in ("Point","MultiPoint","Polygon","MultiPolygon"):
                center=geom if geom.geom_type=="Point" else geom.representative_point()
                pois.append((sid,props,geom,transform(metric,center),transform(metric,geom)))
        except Exception: malformed+=1
    matched_road_ids=set(); road_candidates=[]; roads_matched_by_geometry=0
    for sid,props,geom,gm in roads:
        if sid and sid in road_ids:
            matched_road_ids.add(sid); continue
        # Geometry fallback catches ID-prefix conventions and split/merged linework.
        if any(gm.buffer(3).intersects(old) for old in road_lines):\n            roads_matched_by_geometry+=1; continue
        road_candidates.append({"type":"Feature","geometry":geom.__geo_interface__,"properties":{"osm_id":sid,"review_status":"UNVERIFIED_ROAD_CANDIDATE","highway":props.get("highway"),"name":props.get("name"),"tags":{k:v for k,v in props.items() if not k.startswith("@")}}})
    poi_candidates=[]
    for sid,props,geom,pt in pois:
        # POI records in the existing map use compact p-prefixed IDs; match by proximity.
        if any(pt.distance(old)<=8 for old in poi_points): continue
        poi_candidates.append({"type":"Feature","geometry":geom.__geo_interface__,"properties":{"osm_id":sid,"review_status":"UNVERIFIED_POI_CANDIDATE","name":props.get("name"),"category":next((props.get(k) for k in poi_keys if props.get(k)),None),"tags":{k:v for k,v in props.items() if not k.startswith("@")}}})
    ROADS_OUT.write_text(json.dumps({"type":"FeatureCollection","features":road_candidates},ensure_ascii=False,separators=(",",":")))
    POIS_OUT.write_text(json.dumps({"type":"FeatureCollection","features":poi_candidates},ensure_ascii=False,separators=(",",":")))
    report={"status":"COMPLETED_REQUIRES_REVIEW","source":"Geofabrik daily Kazakhstan OSM PBF","bbox":{"west":WEST,"south":SOUTH,"east":EAST,"north":NORTH},
      "current_map_roads":len(current_roads),"current_map_pois":len(current_pois),
      "fresh_osm_road_objects_in_bbox":len(roads),"fresh_osm_poi_objects_in_bbox":len(pois),
      "road_ids_matched":len(matched_road_ids),"unmatched_road_candidates":len(road_candidates),
      "unmatched_poi_candidates":len(poi_candidates),"malformed_or_skipped":malformed,
      "candidate_files":[str(ROADS_OUT),str(POIS_OUT)],
      "warning":"Candidates are not automatically accepted. Road matching uses 3 m geometry tolerance; POI matching uses 8 m proximity. Inspect all unmatched candidates and current-map omissions before import."}
    REPORT.write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps(report,ensure_ascii=False,indent=2))
if __name__=="__main__":
    try: main()
    except Exception as e:
        print("CONTEXT AUDIT FAILED:",repr(e),file=sys.stderr); sys.exit(1)
