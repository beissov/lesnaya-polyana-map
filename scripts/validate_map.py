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

scripts = re.findall(r"<script>([\\s\\S]*?)</script>", html, flags=re.I)
if len(scripts) != 1:
    raise SystemExit(f"FAIL: expected one inline script, found {len(scripts)}")
script = scripts[0]

match = re.search(r"const DATA=(\\{[\\s\\S]*?\\});\\nconst canvas=", script)
if not match:
    raise SystemExit("FAIL: embedded map data block not found")
data = json.loads(match.group(1))
features = data.get("features", [])
counts = data.get("meta", {}).get("counts", {})
actual = {kind: sum(1 for f in features if f.get("type") == kind)
          for kind in ("building", "road", "poi")}
for kind, count in actual.items():
    if counts.get({"building": "buildings", "road": "roads", "poi": "poi"}[kind]) != count:
        raise SystemExit(f"FAIL: {kind} count does not match metadata")

if actual["building"] < 50 or actual["road"] < 50 or actual["poi"] < 10:
    raise SystemExit(f"FAIL: map data unexpectedly sparse: {actual}")

for f in features:
    coords = f.get("coords")
    if not isinstance(coords, list) or not coords:
        raise SystemExit(f"FAIL: feature {f.get('id')} has no geometry")
    if f["type"] == "building" and len(coords) < 4:
        raise SystemExit(f"FAIL: building {f.get('id')} has an incomplete outline")
    if f["type"] == "road" and len(coords) < 2:
        raise SystemExit(f"FAIL: road {f.get('id')} has fewer than two points")
    for p in coords:
        if len(p) != 2 or not all(isinstance(v, (int, float)) for v in p):
            raise SystemExit(f"FAIL: malformed coordinate in {f.get('id')}")

# The HTML must not depend on remote map tiles, scripts, stylesheets or images.
remote_assets = re.findall(
    r"<(?:script[^>]+src|link[^>]+href|img[^>]+src)=[\\\"']https?://[^\\\"']+",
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
