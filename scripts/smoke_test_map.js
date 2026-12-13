#!/usr/bin/env node
// Runtime smoke test for the self-contained map without network or browser dependencies.
const fs = require("node:fs");
const vm = require("node:vm");

const html = fs.readFileSync("index.html", "utf8");
const match = html.match(/<script>([\s\S]*?)<\/script>/i);
if (!match) throw new Error("Inline map script not found");

const canvasCalls = { evenOddFills: 0, labelDraws: 0, windowFills: 0 };
const ctx = new Proxy({
  setTransform(){}, clearRect(){}, fillRect(){}, save(){}, restore(){},
  beginPath(){}, moveTo(){}, lineTo(){}, closePath(){}, stroke(){},
  arc(){}, fillText(){ canvasCalls.labelDraws++; }, strokeText(){}, measureText(value){ return { width: String(value).length * 6 }; },
  fill(rule){ if (rule === "evenodd") canvasCalls.evenOddFills++; else canvasCalls.windowFills++; }
}, { get(target, key){ return key in target ? target[key] : ()=>{}; } });

const elements = new Map();
function element(id){
  if (!elements.has(id)) {
    elements.set(id, {
      checked: true, value: "", textContent: "",
      classList: { add(){}, remove(){} },
      addEventListener(){}, setPointerCapture(){},
      getBoundingClientRect(){ return { width: 1280, height: 720, left: 0, top: 0 }; },
      getContext(){ return ctx; }
    });
  }
  return elements.get(id);
}

const sandbox = {
  console,
  Math,
  devicePixelRatio: 1,
  document: { getElementById: element },
  window: { addEventListener(){} }
};
vm.runInNewContext(match[1], sandbox, { filename: "index.html:inline-script" });

const dataMatch = match[1].match(/const DATA=(\{[\s\S]*?\});\nconst SITE_EVIDENCE=/);
if (!dataMatch) throw new Error("Embedded DATA block not found by smoke test");
const data = JSON.parse(dataMatch[1]);
if (typeof sandbox.camera !== "function" || typeof sandbox.world !== "function") {
  throw new Error("3D camera projection is not exposed to the runtime");
}
const ground = sandbox.camera(sandbox.world([71.373, 51.003], 0));
const roof = sandbox.camera(sandbox.world([71.373, 51.003], 15));
if (!(roof[1] < ground[1])) throw new Error("Building height does not project upward in 3D");
const beforeTurn = sandbox.camera(sandbox.world([71.380, 51.006], 0));
sandbox.rotateCamera(0.35);
const afterTurn = sandbox.camera(sandbox.world([71.380, 51.006], 0));
if (Math.hypot(beforeTurn[0] - afterTurn[0], beforeTurn[1] - afterTurn[1]) < 1) {
  throw new Error("Camera rotation does not change projected geometry");
}
sandbox.rotateCamera(-0.35);

if (typeof sandbox.makeBuildingFaces !== "function" || typeof sandbox.drawPitchedRoof !== "function") {
  throw new Error("Detailed architectural building renderer is not available");
}
if (typeof sandbox.drawBuildingLabels !== "function") {
  throw new Error("Readable building-number overlay is not available");
}
sandbox.zoom(2);
sandbox.drawBuildingLabels();
if (canvasCalls.labelDraws < 1) {
  throw new Error("Building-number overlay did not draw enough address labels: " + canvasCalls.labelDraws);
}
const buildingFaces = sandbox.makeBuildingFaces();
const roofFaces = buildingFaces.filter(face => face.kind === "roof");
if (roofFaces.length !== 172 || !roofFaces.every(face => Array.isArray(face.geoRings) && face.geoRings.length)) {
  throw new Error("Roof geometry was not preserved for every building footprint");
}
const house49Walls = buildingFaces.filter(face => face.kind === "wall" && face.f.id === "w1499409500")
  .sort((a, b) => {
    const a0 = sandbox.project(a.edge[0]), a1 = sandbox.project(a.edge[1]);
    const b0 = sandbox.project(b.edge[0]), b1 = sandbox.project(b.edge[1]);
    return Math.hypot(b1[0] - b0[0], b1[1] - b0[1]) - Math.hypot(a1[0] - a0[0], a1[1] - a0[1]);
  });
canvasCalls.windowFills = 0;
if (!house49Walls.length) throw new Error("House 49 wall faces are missing");
sandbox.drawWindows(house49Walls[0]);
if (canvasCalls.windowFills < 30) {
  throw new Error("Documented five-storey house 49 must render multiple rows of windows; got " + canvasCalls.windowFills);
}
const pitchedRoofs = roofFaces.filter(face => sandbox.drawPitchedRoof(face));
const house48Feature = data.features.find(f => f.id === "w1499409499");
if (!house48Feature || sandbox.buildingHeight(house48Feature) !== 15) {
  throw new Error("House 48 documented five-by-three-metre height override was not applied");
}
const house49Feature = data.features.find(f => f.id === "w1499409500");
if (!house49Feature || sandbox.buildingHeight(house49Feature) !== 15) {
  throw new Error("House 49 documented five-by-three-metre height override was not applied");
}
const house49Roof = roofFaces.find(face => face.f.id === "w1499409500");
if (!house49Roof || !sandbox.drawPitchedRoof(house49Roof)) {
  throw new Error("House 49 documented attic pitched roof was not generated");
}
sandbox.show(house49Feature);
const house49PhotoCard = sandbox.document.getElementById("detail").innerHTML;
if (!house49PhotoCard.includes("октябрь 2024") || !house49PhotoCard.includes("технический отчёт КЖК") || !house49PhotoCard.includes("19%") || !house49PhotoCard.includes("визуальная гипотеза")) {
  throw new Error("House 49 card does not expose address-tagged construction photos");
}
if (sandbox.buildingHeight(house48Feature) !== 15) {
  throw new Error("House 48 documented five-by-three-metre height override was not applied");
}
const house48Roof = roofFaces.find(face => face.f.id === "w1499409499");
if (!house48Roof || !sandbox.drawPitchedRoof(house48Roof)) {
  throw new Error("House 48 documented attic pitched roof was not generated");
}
sandbox.show(house48Feature);
const house48Detail = sandbox.document.getElementById("detail").innerHTML;
if (!house48Detail.includes("технический отчёт КЖК") || !house48Detail.includes("2+2+1")) {
  throw new Error("House 48 card does not expose the primary technical evidence");
}
if (pitchedRoofs.length < 10) {
  throw new Error("Low-rise pitched roof geometry was not generated");
}

if (typeof sandbox.buildLandscapeDesign !== "function" || typeof sandbox.landscapeBlocked !== "function") {
  throw new Error("Landscape design layer is not available");
}
const landscape = sandbox.buildLandscapeDesign();
const landscapeTypes = Object.fromEntries(
  [...new Set(landscape.items.map(item => item.type))].map(type => [
    type, landscape.items.filter(item => item.type === type).length
  ])
);
if (landscape.paths.length < 2 || !landscapeTypes.tree || !landscapeTypes.lamp ||
    !landscapeTypes.bench || !landscapeTypes.bed || !landscapeTypes.bin || !landscapeTypes.shrub) {
  throw new Error("Landscape layer is missing a required design element: " + JSON.stringify(landscapeTypes));
}
for (const item of landscape.items) {
  const point = sandbox.project(item.p);
  if (sandbox.landscapeBlocked(point[0], point[1])) {
    throw new Error("A proposed landscape object overlaps a building footprint");
  }
}
for (const line of landscape.paths) {
  for (let i = 1; i < line.length; i++) {
    const a = sandbox.project(line[i - 1]), b = sandbox.project(line[i]);
    const steps = Math.max(1, Math.ceil(Math.hypot(b[0] - a[0], b[1] - a[1]) / 4));
    for (let j = 0; j <= steps; j++) {
      const t = j / steps;
      if (sandbox.landscapeBlocked(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)) {
        throw new Error("A proposed pedestrian path lacks clearance from a building footprint");
      }
    }
  }
}
const landscapeToggle = sandbox.document.getElementById("landscape");
if (typeof landscapeToggle.onchange !== "function") {
  throw new Error("Landscape visibility toggle is not wired");
}
landscapeToggle.checked = false;
landscapeToggle.onchange();
if (!sandbox.document.getElementById("stats").textContent.includes("0 проектных элементов")) {
  throw new Error("Landscape layer does not switch off cleanly");
}
landscapeToggle.checked = true;
landscapeToggle.onchange();

const house48 = data.features.find(f => f.id === "w1499409499");
const house24 = data.features.find(f => f.id === "w372867122");
const house49 = data.features.find(f => f.id === "w1499409500");
if (!house48 || house48.house !== "48" || !house24 || house24.house !== "24" || !house49 || house49.house !== "49") {
  throw new Error("Building evidence references no longer match the expected OSM address records");
}
sandbox.show(house48);
let detailHtml = sandbox.document.getElementById("detail").innerHTML;
if (!detailHtml.includes("DCZb4vjPJt0") || !detailHtml.includes("аэро-облёт 360") || !detailHtml.includes("официальную фотогалерею") || !detailHtml.includes("фотоархив Korter")) {
  throw new Error("House 48 detail card is missing its official photo reference or site-wide 360 aerial source");
}
if (!detailHtml.includes('target="_blank"') || !detailHtml.includes('rel="noopener noreferrer"')) {
  throw new Error("External evidence links are missing safe new-tab attributes");
}
sandbox.show(house24);
detailHtml = sandbox.document.getElementById("detail").innerHTML;
if (!detailHtml.includes("2gis.kz") || !detailHtml.includes("yandex.kz")) {
  throw new Error("House 24 detail card is missing its address-linked map/photo references");
}
sandbox.show(house49);
detailHtml = sandbox.document.getElementById("detail").innerHTML;
if (!detailHtml.includes("DChMditoBDZ") || !detailHtml.includes("октябрь 2024")) {
  throw new Error("House 49 detail card is missing its official address reference");
}
const unverifiedHouse = buildingsForEvidence => buildingsForEvidence.find(f => f.id === "w1101642539");
sandbox.show(unverifiedHouse(data.features.filter(f => f.type === "building")));
detailHtml = sandbox.document.getElementById("detail").innerHTML;
if (!detailHtml.includes("индивидуальная фотография пока не подтверждена")) {
  throw new Error("Unmatched buildings must not be presented as photo-verified");
}
const buildings = data.features.filter(f => f.type === "building");
const relations = buildings.filter(f => f.osm_type === "relation");
const footprints = buildings.reduce((n, f) => n + (f.polygons ? f.polygons.length : 1), 0);

if (buildings.length !== 162) throw new Error("Expected 162 building objects, got " + buildings.length);
if (relations.length !== 11) throw new Error("Expected 11 multipolygon relations, got " + relations.length);
if (footprints !== 172) throw new Error("Expected 172 outer footprints, got " + footprints);
if (canvasCalls.evenOddFills < footprints) {
  throw new Error("Not all polygon parts were rendered with even-odd fill: " + canvasCalls.evenOddFills);
}
console.log("PASS: map script executed in a browser-like canvas runtime");
console.log("PASS: rendered multipart buildings and courtyard holes");
console.log("PASS: readable building-number overlay draws " + canvasCalls.labelDraws + " label texts above the geometry");
console.log("PASS: perspective camera projects building height and supports rotation");
console.log("PASS: " + roofFaces.length + " roofs retain real footprints; " + pitchedRoofs.length + " low-rise roofs receive pitched geometry");
console.log("PASS: conceptual landscape layer includes paths, trees, lamps, benches, bins, shrubs and flowerbeds");
console.log("PASS: generated landscape objects and pedestrian paths maintain clearance from mapped buildings");
console.log("PASS: landscape layer visibility toggle works");
console.log("PASS: " + buildings.length + " building objects / " + footprints + " footprint parts / " + relations.length + " relations");
