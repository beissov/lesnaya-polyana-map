#!/usr/bin/env python3
"""Validate the self-contained offline map before publishing."""
import json
import re
import subprocess
import tempfile
from pathlib import Path

html_path = Path("index.html")
if not html_path.exists():
    raise SystemExit("FAIL: index.html is missing")
html = html_path.read_text(encoding="utf-8")

scripts = re.findall(r"<script>([\s\S]*?)</script>", html, flags=re.I)
if len(scripts) != 1:
    raise SystemExit(f"FAIL: expected one inline script, found {len(scripts)}")
script = scripts[0]

match = re.search(r"const DATA=(\{[\s\S]*?\});\nconst SITE_EVIDENCE=", script)
if not match:
    raise SystemExit("FAIL: embedded map data block not found")
data = json.loads(match.group(1))
features = data.get("features", [])
counts = data.get("meta", {}).get("counts", {})
if counts.get("features") != len(features):
    raise SystemExit(f"FAIL: total feature count mismatch: metadata={counts.get('features')} actual={len(features)}")
actual = {kind: sum(1 for f in features if f.get("type") == kind)
          for kind in ("building", "road", "poi")}
keys = {"building": "buildings", "road": "roads", "poi": "poi"}
for kind, count in actual.items():
    if counts.get(keys[kind]) != count:
        raise SystemExit(f"FAIL: {kind} count does not match metadata")

if actual["building"] < 50 or actual["road"] < 50 or actual["poi"] < 10:
    raise SystemExit(f"FAIL: map data unexpectedly sparse: {actual}")

ids = [f.get("id") for f in features]
if len(ids) != len(set(ids)):
    raise SystemExit("FAIL: duplicate feature IDs")

# Building-photo references must point to real OSM building IDs in this map.
evidence_match = re.search(r"const BUILDING_EVIDENCE=(\{[\s\S]*?\});\nconst BUILDING_ARCHITECTURES=", script)
if not evidence_match:
    raise SystemExit("FAIL: building evidence registry is missing")
evidence_ids = re.findall(r"^\s*['\"](w\d+|r\d+)['\"]:\s*\{", evidence_match.group(1), flags=re.M)
if not evidence_ids:
    raise SystemExit("FAIL: building evidence registry contains no building IDs")
unknown_evidence_ids = sorted(set(evidence_ids) - set(ids))
if unknown_evidence_ids:
    raise SystemExit("FAIL: building evidence references unknown OSM IDs: " + ", ".join(unknown_evidence_ids))
if "аэро-облёт 360" not in script or "noopener noreferrer" not in script:
    raise SystemExit("FAIL: evidence links or safe external-link attributes are missing")
if "const BUILDING_ARCHITECTURES=" not in script or "w1499409499" not in script or "w1499409500" not in script:
    raise SystemExit("FAIL: evidence-based architectural registry for house 48 is missing")


footprints = 0

def check_ring(ring, feature_id):
    if not isinstance(ring, list) or len(ring) < 4 or ring[0] != ring[-1]:
        raise SystemExit(f"FAIL: invalid or unclosed polygon ring in {feature_id}")
    for p in ring:
        if not isinstance(p, list) or len(p) != 2 or not all(isinstance(v, (int, float)) for v in p):
            raise SystemExit(f"FAIL: malformed coordinate in {feature_id}")

for f in features:
    coords = f.get("coords")
    if not isinstance(coords, list) or not coords:
        raise SystemExit(f"FAIL: feature {f.get('id')} has no geometry")
    if f["type"] == "building":
        if len(coords) < 4:
            raise SystemExit(f"FAIL: building {f.get('id')} has an incomplete outline")
        polygons = f.get("polygons", [[coords]])
        if not isinstance(polygons, list) or not polygons:
            raise SystemExit(f"FAIL: building {f.get('id')} has invalid multipart geometry")
        footprints += len(polygons)
        for polygon in polygons:
            if not isinstance(polygon, list) or not polygon:
                raise SystemExit(f"FAIL: empty polygon in {f.get('id')}")
            for ring in polygon:
                check_ring(ring, f.get("id"))
        if f.get("osm_type") == "relation" and not str(f.get("id", "")).startswith("r"):
            raise SystemExit(f"FAIL: relation building {f.get('id')} has invalid OSM ID")
        if f.get("osm_type") == "relation":
            if (f.get("tags") or {}).get("type") != "multipolygon":
                raise SystemExit(f"FAIL: relation building {f.get('id')} is missing type=multipolygon")
            if (f.get("tags") or {}).get("building:levels") is None and "levels" in f:
                raise SystemExit(f"FAIL: relation building {f.get('id')} invents a floor count")
            if polygons[0][0] != coords:
                raise SystemExit(f"FAIL: primary coordinates mismatch for relation {f.get('id')}")
    elif f["type"] == "road" and len(coords) < 2:
        raise SystemExit(f"FAIL: road {f.get('id')} has fewer than two points")
    if f["type"] != "building":
        for p in coords:
            if len(p) != 2 or not all(isinstance(v, (int, float)) for v in p):
                raise SystemExit(f"FAIL: malformed coordinate in {f.get('id')}")

if counts.get("buildingFootprints") != footprints:
    raise SystemExit(f"FAIL: footprint count mismatch: metadata={counts.get('buildingFootprints')} actual={footprints}")

relation_count = sum(1 for f in features if f.get("type") == "building" and f.get("osm_type") == "relation")
if data.get("meta", {}).get("relationCount") != relation_count:
    raise SystemExit(f"FAIL: relation count mismatch: metadata={data.get('meta', {}).get('relationCount')} actual={relation_count}")

# No external map tiles, scripts, stylesheets or images may be loaded.
remote_assets = re.findall(
    r"""<(?:script[^>]+src|link[^>]+href|img[^>]+src)=["']https?://[^"']+""",
    html, flags=re.I
)
if remote_assets:
    raise SystemExit("FAIL: external asset dependency found; map must be offline")

with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tmp:
    tmp.write(script)
    js_path = tmp.name
try:
    subprocess.run(["node", "--check", js_path], check=True, capture_output=True, text=True)
finally:
    Path(js_path).unlink(missing_ok=True)

print("PASS: embedded JSON is valid")
print(f"PASS: {actual['building']} buildings, {actual['road']} roads, {actual['poi']} POIs")
print("PASS: all geometries are structurally valid")
print("PASS: no remote map/script/style/image assets")
print("PASS: JavaScript syntax check")
