#!/usr/bin/env bash
# Extract complete OSM building geometry, including multipolygon relations.
set -euo pipefail

if [[ $# -ne 3 ]]; then
  echo "Usage: $0 INPUT.osm.pbf 'west,south,east,north' OUTPUT.geojson" >&2
  exit 2
fi

INPUT=$1
BBOX=$2
OUTPUT=$3

if [[ ! -s "$INPUT" ]]; then
  echo "Input PBF is missing or empty: $INPUT" >&2
  exit 1
fi
if ! command -v osmium >/dev/null 2>&1; then
  echo "osmium-tool is required (install package osmium-tool)." >&2
  exit 1
fi

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

osmium extract -b "$BBOX" --strategy=smart \
  "$INPUT" -o "$WORK/bbox.osm.pbf" --overwrite

# Include both tagged building ways and building multipolygon relations.
osmium tags-filter "$WORK/bbox.osm.pbf" \
  w/building r/building \
  -o "$WORK/buildings.osm.pbf" --overwrite

# Refuse incomplete relation/member geometry before converting it to GeoJSON.
osmium check-refs --check-relations "$WORK/buildings.osm.pbf"

mkdir -p "$(dirname "$OUTPUT")"
osmium export "$WORK/buildings.osm.pbf" \
  --stop-on-error --show-errors \
  --attributes=type,id --add-unique-id=type_id \
  -o "$OUTPUT" --overwrite

test -s "$OUTPUT"
echo "Building export created: $OUTPUT"
