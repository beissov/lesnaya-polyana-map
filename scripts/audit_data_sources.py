#!/usr/bin/env python3
"""Live, non-destructive connectivity/capability audit for map data sources.

No imagery is saved or uploaded. The Esri export probe is read into memory only.
"""
import json
import time
import urllib.parse
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

UA = "LesnayaPolyanaMapDataAudit/1.0 (read-only capability probe)"
BBOX = "71.360,50.994,71.386,51.012"
REPORT = {"checked_at": datetime.now(timezone.utc).isoformat(), "bbox_wgs84": BBOX, "tests": []}


def request(url, method="GET", timeout=35, max_bytes=12_000_000):
    req = urllib.request.Request(url, headers={"User-Agent": UA}, method=method)
    started = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read(max_bytes + 1)
            return {
                "ok": True, "http_status": r.status,
                "content_type": r.headers.get("Content-Type"),
                "content_length_header": r.headers.get("Content-Length"),
                "bytes_read": len(data), "truncated": len(data) > max_bytes,
                "elapsed_seconds": round(time.time() - started, 2),
                "sample": data[:256], "data": data if len(data) <= max_bytes else b""
            }
    except Exception as e:
        return {"ok": False, "error": type(e).__name__ + ": " + str(e)[:500],
                "elapsed_seconds": round(time.time() - started, 2)}


def add(name, result, notes=None):
    safe = {k: v for k, v in result.items() if k not in ("sample", "data")}
    if "sample" in result:
        safe["response_preview"] = result["sample"].decode("utf-8", "replace")[:180]
    if notes:
        safe["notes"] = notes
    REPORT["tests"].append({"name": name, **safe})
    print(name + ": " + ("OK" if result.get("ok") else "FAILED"))



def test_openaerialmap():
    catalog = request("https://api.imagery.hotosm.org/stac/collections", timeout=20, max_bytes=4_000_000)
    if catalog.get("ok"):
        try:
            collection_obj = json.loads(catalog["data"])
            catalog["collection_ids"] = [x.get("id") for x in collection_obj.get("collections", [])]
        except Exception as e:
            catalog["ok"] = False
            catalog["parse_error"] = str(e)
    add("OpenAerialMap STAC collection catalog", catalog,
        "Catalog is inspected to distinguish aerial imagery from elevation and other ancillary collections.")

    url = "https://api.imagery.hotosm.org/stac/search?" + urllib.parse.urlencode({
        "bbox": BBOX, "limit": "100", "collections": "openaerialmap"
    })
    r = request(url, timeout=25, max_bytes=8_000_000)
    if not r.get("ok"):
        add("OpenAerialMap imagery collection search", r)
        return
    try:
        obj = json.loads(r["data"])
        items = obj.get("features", [])
        r["item_count_in_bbox"] = len(items)
        r["number_returned"] = len(items)
        r["next_page_available"] = any(link.get("rel") == "next" for link in obj.get("links", []))
        r["items"] = [{
            "id": item.get("id"),
            "collection": item.get("collection"),
            "datetime": (item.get("properties") or {}).get("datetime"),
            "gsd": (item.get("properties") or {}).get("gsd") or (item.get("properties") or {}).get("eo:gsd"),
            "license": (item.get("properties") or {}).get("license"),
            "platform": (item.get("properties") or {}).get("platform"),
            "assets": list((item.get("assets") or {}).keys())
        } for item in items]
    except Exception as e:
        r["ok"] = False
        r["parse_error"] = str(e)
    add("OpenAerialMap imagery collection search", r,
        "Exact target bbox queried in the aerial imagery collection only. Returned items still require footprint, date, GSD, license and asset validation.")

    all_imagery_url = "https://api.imagery.hotosm.org/stac/search?" + urllib.parse.urlencode({
        "bbox": BBOX, "limit": "100",
        "collections": "maxar-opendata,noaa-emergency-response,planet-opendata,vantor-opendata"
    })
    q = request(all_imagery_url, timeout=25, max_bytes=8_000_000)
    if q.get("ok"):
        try:
            obj = json.loads(q["data"])
            items = obj.get("features", [])
            q["item_count_in_bbox"] = len(items)
            q["items"] = [{
                "id": item.get("id"),
                "collection": item.get("collection"),
                "datetime": (item.get("properties") or {}).get("datetime"),
                "gsd": (item.get("properties") or {}).get("gsd") or (item.get("properties") or {}).get("eo:gsd"),
                "license": (item.get("properties") or {}).get("license"),
                "assets": list((item.get("assets") or {}).keys())
            } for item in items]
        except Exception as e:
            q["ok"] = False
            q["parse_error"] = str(e)
    add("OpenAerialMap partner imagery collections search", q,
        "Searches the other imagery collections separately from the 30 m Copernicus DEM collection.")



def test_nipd():
    base = "https://map.gov.kz/geoserver/ows"
    url = base + "?" + urllib.parse.urlencode({
        "service": "WFS", "version": "2.0.0", "request": "GetCapabilities"
    })
    r = request(url, max_bytes=8_000_000)
    if not r.get("ok"):
        add("Kazakhstan NIPD GeoServer WFS capabilities", r)
        return
    names = []
    try:
        root = ET.fromstring(r["data"])
        for node in root.iter():
            if node.tag.endswith("}FeatureType") or node.tag == "FeatureType":
                for child in node:
                    if child.tag.endswith("}Name") or child.tag == "Name":
                        names.append((child.text or "").strip())
    except Exception as e:
        r["ok"] = False
        r["parse_error"] = str(e)
    r["building_layer_names"] = [n for n in names if "build" in n.lower() or "zdani" in n.lower()]
    add("Kazakhstan NIPD GeoServer WFS capabilities", r,
        "WFS layer names are enumerated from live GetCapabilities; this does not prove local-area coverage.")
    target = next((n for n in names if n.lower() in ("openmap:buildings_a", "buildings_a")), None)
    if target:
        get_url = base + "?" + urllib.parse.urlencode({
            "service": "WFS", "version": "2.0.0", "request": "GetFeature",
            "typeNames": target, "count": "1", "outputFormat": "application/json"
        })
        q = request(get_url, max_bytes=1_000_000)
        add("Kazakhstan NIPD building layer sample feature", q,
            "At most one feature requested; this is an endpoint test, not a coverage test.")
    else:
        add("Kazakhstan NIPD building layer sample feature",
            {"ok": False, "error": "Expected openmap:buildings_a was not listed by WFS capabilities."})


def test_esri():
    base = "https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer"
    meta = request(base + "?f=pjson", max_bytes=3_000_000)
    if not meta.get("ok"):
        add("Esri World Imagery service metadata", meta)
        return
    try:
        obj = json.loads(meta["data"])
        meta["service_description"] = obj.get("description")
        meta["capabilities"] = obj.get("capabilities")
        meta["max_image_width"] = obj.get("maxImageWidth")
        meta["max_image_height"] = obj.get("maxImageHeight")
        meta["spatial_reference"] = obj.get("spatialReference", {}).get("latestWkid")
    except Exception as e:
        meta["ok"] = False
        meta["parse_error"] = str(e)
    add("Esri World Imagery service metadata", meta)
    if not meta.get("ok"):
        return
    params = {
        "bbox": BBOX, "bboxSR": "4326", "imageSR": "4326",
        "size": "4096,4096", "format": "jpgpng", "f": "image"
    }
    url = base + "/export?" + urllib.parse.urlencode(params)
    img = request(url, timeout=60, max_bytes=12_000_000)
    if img.get("ok"):
        img["is_image"] = (img.get("content_type") or "").lower().startswith("image/")
        img["image_saved"] = False
        img["image_size_requested"] = "4096x4096"
        if not img["is_image"]:
            img["ok"] = False
    add("Esri imagery export at 4096x4096 (memory-only; not retained)", img,
        "A successful response proves export access only. It does not grant offline redistribution rights or establish imagery positional accuracy.")


def main():
    test_nipd()
    test_openaerialmap()
    test_esri()
    add("OpenStreetMap Overpass status", request("https://overpass-api.de/api/status", max_bytes=100_000),
        "Status endpoint only; use Overpass for read-only extracts, not the OSM editing API.")
    add("Geofabrik Kazakhstan extract availability",
        request("https://download.geofabrik.de/asia/kazakhstan-latest.osm.pbf", method="HEAD", max_bytes=100_000),
        "HEAD request only; no country extract downloaded.")
    with open("data-source-audit.json", "w", encoding="utf-8") as f:
        json.dump(REPORT, f, ensure_ascii=False, indent=2)
    failed = sum(not t.get("ok", False) for t in REPORT["tests"])
    print("Wrote data-source-audit.json; failed probes:", failed)
    # A failed external service probe is a finding, not a broken CI build.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
