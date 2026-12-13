#!/usr/bin/env python3
"""Read-only comparison of embedded roads/POIs against fresh Geofabrik OSM."""
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
from shapely.geometry import shape, box, Point, LineString
from shapely.ops import transform

WEST, SOUTH, EAST, NORTH = 71.360, 50.994, 71.386, 51.012
ROOT = Path(".")
EXPORTED = ROOT / "review" / "geofabrik_context.geojson"
REPORT = ROOT / "review" / "geofabrik_context_audit.json"
ROADS_OUT = ROOT / "review" / "geofabrik_unmatched_roads.geojson"
POIS_OUT = ROOT / "review" / "geofabrik_unmatched_pois.geojson"
LANDSCAPE_OUT = ROOT / "review" / "geofabrik_landscape_candidates.geojson"


def metric(x, y, z=None):
    return (
        (np.asarray(x) - (WEST + EAST) / 2) * 111320 * math.cos(math.radians((SOUTH + NORTH) / 2)),
        (np.asarray(y) - (SOUTH + NORTH) / 2) * 111320,
    )


def source_id(props):
    typ, raw = props.get("@type"), props.get("@id")
    prefix = {"way": "w", "relation": "r", "node": "n"}.get(typ, "")
    return prefix + str(raw) if typ and raw is not None else None


def main():
    if not EXPORTED.exists():
        raise RuntimeError(f"Missing {EXPORTED}")
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    match = re.search(r"const DATA=(\{.*?\});\s*const canvas=", html, re.S)
    if not match:
        raise RuntimeError("Embedded map DATA not found")
    data = json.loads(match.group(1))
    area = box(WEST, SOUTH, EAST, NORTH)

    current_roads = [f for f in data["features"] if f.get("type") == "road"]
    current_pois = [f for f in data["features"] if f.get("type") == "poi"]
    road_ids = {f["id"] for f in current_roads if re.match(r"^[wrn]\d+$", f.get("id", ""))}
    road_lines, poi_points = [], []
    for feature in current_roads:
        try:
            line = LineString(feature["coords"])
            if line.is_valid and not line.is_empty:
                road_lines.append(transform(metric, line))
        except Exception:
            pass
    for feature in current_pois:
        try:
            poi_points.append(transform(metric, Point(feature["coords"][0])))
        except Exception:
            pass

    raw = json.loads(EXPORTED.read_text(encoding="utf-8"))
    roads, pois, landscape, malformed = [], [], [], 0
    poi_keys = {
        "amenity", "shop", "tourism", "leisure", "office", "healthcare",
        "public_transport", "education", "emergency", "craft", "railway",
    }
    landscape_keys = {"natural", "landuse", "landcover", "waterway", "plant", "barrier", "man_made"}
    landscape_amenities = {"bench", "waste_basket", "fountain", "drinking_water", "bicycle_parking", "picnic_table", "bbq", "shelter", "toilets", "waste_disposal", "lounger"}
    for feature in raw.get("features", []):
        props = feature.get("properties") or {}
        try:
            geom = shape(feature["geometry"])
            if geom.is_empty or not area.intersects(geom):
                continue
            sid = source_id(props)
            if props.get("highway") and geom.geom_type in ("LineString", "MultiLineString"):
                roads.append((sid, props, geom, transform(metric, geom)))
            elif (
                any(props.get(key) for key in landscape_keys)
                or props.get("leisure") in {"park", "garden", "nature_reserve", "recreation_ground", "playground", "pitch"}
                or props.get("amenity") in landscape_amenities
                or props.get("highway") == "street_lamp"
            ) and geom.geom_type in (
                "Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon"
            ):
                landscape.append((sid, props, geom, transform(metric, geom)))
            elif any(props.get(key) for key in poi_keys) and geom.geom_type in (
                "Point", "MultiPoint", "Polygon", "MultiPolygon"
            ):
                pois.append((sid, props, geom, transform(metric, geom)))
        except Exception:
            malformed += 1

    matched_road_ids, roads_matched_by_geometry, road_candidates = set(), 0, []
    fresh_road_geometries = [item[3] for item in roads]
    for sid, props, geom, metric_geom in roads:
        if sid and sid in road_ids:
            matched_road_ids.add(sid)
            continue
        if any(metric_geom.buffer(3).intersects(old) for old in road_lines):
            roads_matched_by_geometry += 1
            continue
        road_candidates.append({
            "type": "Feature",
            "geometry": geom.__geo_interface__,
            "properties": {
                "osm_id": sid,
                "review_status": "UNVERIFIED_ROAD_CANDIDATE",
                "highway": props.get("highway"),
                "name": props.get("name"),
                "tags": {k: v for k, v in props.items() if not k.startswith("@")},
            },
        })

    poi_candidates = []
    for sid, props, geom, metric_geom in pois:
        # Match against the full polygon/point footprint, not only its representative point.
        if any(metric_geom.buffer(3).distance(old) <= 5 for old in poi_points):
            continue
        poi_candidates.append({
            "type": "Feature",
            "geometry": geom.__geo_interface__,
            "properties": {
                "osm_id": sid,
                "review_status": "UNVERIFIED_POI_CANDIDATE",
                "name": props.get("name"),
                "category": next((props.get(k) for k in poi_keys if props.get(k)), None),
                "tags": {k: v for k, v in props.items() if not k.startswith("@")},
            },
        })

    landscape_candidates = []
    for sid, props, geom, metric_geom in landscape:
        landscape_candidates.append({
            "type": "Feature",
            "geometry": geom.__geo_interface__,
            "properties": {
                "osm_id": sid,
                "review_status": "UNVERIFIED_LANDSCAPE_CANDIDATE",
                "name": props.get("name"),
                "category": next((props.get(k) for k in landscape_keys if props.get(k)), props.get("leisure") or props.get("amenity") or "street_lamp"),
                "tags": {k: v for k, v in props.items() if not k.startswith("@")},
            },
        })

    current_roads_unmatched = sum(
        1 for old in road_lines if not any(old.buffer(3).intersects(fresh) for fresh in fresh_road_geometries)
    )
    current_poi_stale = []
    fresh_poi_and_landscape = pois + landscape
    for feature in current_pois:
        try:
            old = transform(metric, Point(feature["coords"][0]))
            if not any(metric_geom.buffer(3).distance(old) <= 5 for _, _, _, metric_geom in fresh_poi_and_landscape):
                current_poi_stale.append({
                    "id": feature.get("id"),
                    "name": feature.get("name"),
                    "kind": feature.get("kind"),
                    "coords": feature.get("coords", [[]])[0],
                })
        except Exception:
            continue
    current_pois_unmatched = len(current_poi_stale)

    ROADS_OUT.write_text(json.dumps(
        {"type": "FeatureCollection", "features": road_candidates},
        ensure_ascii=False, separators=(",", ":"),
    ))
    POIS_OUT.write_text(json.dumps(
        {"type": "FeatureCollection", "features": poi_candidates},
        ensure_ascii=False, separators=(",", ":"),
    ))
    report = {
        "status": "COMPLETED_REQUIRES_REVIEW",
        "source": "Geofabrik daily Kazakhstan OSM PBF",
        "bbox": {"west": WEST, "south": SOUTH, "east": EAST, "north": NORTH},
        "current_map_roads": len(current_roads),
        "current_map_pois": len(current_pois),
        "fresh_osm_road_objects_in_bbox": len(roads),
        "fresh_osm_poi_objects_in_bbox": len(pois),
        "road_ids_matched": len(matched_road_ids),
        "roads_matched_by_geometry": roads_matched_by_geometry,
        "current_map_roads_without_fresh_match": current_roads_unmatched,
        "unmatched_road_candidates": len(road_candidates),
        "current_map_pois_without_fresh_match": current_pois_unmatched, 
        "current_map_poi_stale_candidates": current_poi_stale,
        "unmatched_poi_candidates": len(poi_candidates),
        "malformed_or_skipped": malformed,
        "candidate_files": [str(ROADS_OUT), str(POIS_OUT)],
        "warning": (
            "Candidates are not automatically accepted. Road matching uses a 3 m geometry tolerance. "
            "POI matching checks whether a current mapped point falls inside or within 5 m of a candidate "
            "footprint. Unmatched objects require manual review before import."
        ),
    }
    LANDSCAPE_OUT.write_text(json.dumps(
        {"type": "FeatureCollection", "features": landscape_candidates},
        ensure_ascii=False, separators=(",", ":"),
    ))
    report["fresh_osm_landscape_objects_in_bbox"] = len(landscape)
    report["unmatched_landscape_candidates"] = len(landscape_candidates)
    report["landscape_candidate_file"] = str(LANDSCAPE_OUT)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("CONTEXT AUDIT FAILED:", repr(error), file=sys.stderr)
        sys.exit(1)
