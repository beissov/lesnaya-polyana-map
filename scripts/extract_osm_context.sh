#!/usr/bin/env bash
# Extract roads, POIs and landscape/green-infrastructure features from fresh OSM PBF for review.
set -euo pipefail
if [[ $# -ne 3 ]]; then
  echo "Usage: $0 INPUT.osm.pbf 'west,south,east,north' OUTPUT.geojson" >&2
  exit 2
fi
INPUT=$1; BBOX=$2; OUTPUT=$3
[[ -s "$INPUT" ]] || { echo "Input PBF is missing or empty: $INPUT" >&2; exit 1; }
command -v osmium >/dev/null 2>&1 || { echo "osmium-tool is required." >&2; exit 1; }
WORK=$(mktemp -d); trap 'rm -rf "$WORK"' EXIT
osmium extract -b "$BBOX" --strategy=smart "$INPUT" -o "$WORK/bbox.osm.pbf" --overwrite
# Roads are ways; POIs may be nodes, ways, or multipolygon relations.
osmium tags-filter "$WORK/bbox.osm.pbf" \
  w/highway nwr/highway=street_lamp \
  nwr/natural nwr/landuse nwr/landcover nwr/waterway nwr/plant nwr/barrier nwr/man_made \
  nwr/amenity nwr/shop nwr/tourism nwr/leisure nwr/office nwr/healthcare \
  nwr/public_transport nwr/education nwr/emergency nwr/craft nwr/railway \
  -o "$WORK/context.osm.pbf" --overwrite
osmium check-refs --check-relations "$WORK/context.osm.pbf"
mkdir -p "$(dirname "$OUTPUT")"
osmium export "$WORK/context.osm.pbf" --stop-on-error --show-errors \
  --attributes=type,id --add-unique-id=type_id -o "$OUTPUT" --overwrite
test -s "$OUTPUT"
echo "Road/POI/landscape review extract created: $OUTPUT"
