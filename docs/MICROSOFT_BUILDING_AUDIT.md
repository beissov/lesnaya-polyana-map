# Microsoft building-footprint audit

This repository includes a review-only audit that compares the current embedded OpenStreetMap building polygons with Microsoft's Global ML Building Footprints.

- Upstream dataset: https://github.com/microsoft/GlobalMLBuildingFootprints
- Dataset release used by the audit: 2026-11-12
- License: CDLA Permissive 2.0
- Target area: west 71.360, south 50.994, east 71.386, north 51.012 (WGS84)
- Microsoft index: https://bfppub.blob.core.windows.net/%24web/2026-11-12/dataset-links.csv

The audit computes Bing zoom-9 quadkeys from the target bounding box, downloads only matching regional shards, and filters their GeoJSONL features to the map area. It compares candidate geometries with existing OSM building polygons using a 2.5 m local buffer to reduce false differences caused by positional offsets.

**Safety rule:** generated polygons are unverified review candidates. The workflow does not modify `index.html`, does not upload anything to OpenStreetMap, and does not automatically accept Microsoft detections. Each candidate must be visually checked against suitable imagery before import.

Run locally with Python 3.12 and Shapely installed:

```bash
python -m pip install shapely
python scripts/audit_microsoft_buildings.py
```

The report and candidate GeoJSON are written to `review/`. GitHub Actions also uploads them as a short-lived workflow artifact.
