// Liest alle festen Blitzer aus den Spieldateien. Nutzt den Parser von
// TruckSim Maps (github.com/truckermudgeon/maps, GPL-3.0).
// Aufruf: tsx blitzer_export.ts <Spielordner> <Zielordner>
import { toMapPosition } from '@truckermudgeon/map/prefabs';
import fs from 'node:fs';
import path from 'node:path';
import { parseMapFiles } from './game-files/map-files-parser';

const [spiel, ziel] = process.argv.slice(2);
const dateien = fs
  .readdirSync(spiel!)
  .filter(n => n.endsWith('.scs'))
  .map(n => path.join(spiel!, n));

const ergebnis = parseMapFiles(dateien, { includeDlc: true, mode: 'all' });
if (ergebnis.data !== 'all') throw new Error('keine Kartendaten');
const karte = ergebnis.mapData;

const istBlitzer = (text: string) => /speed|radar|camera/i.test(text);
const parameter = new Map<string, number>();
const orte: [number, number][] = [];
const aktionen = new Map<string, number>(); // zur Fehlersuche: was gibt es überhaupt?
const merken = (aktion: string, x: number, y: number, werte: unknown = []) => {
  aktionen.set(aktion, (aktionen.get(aktion) ?? 0) + 1);
  const zusatz = Array.isArray(werte) ? werte.join(' | ') : '';
  if (aktion === 'offence') parameter.set(zusatz, (parameter.get(zusatz) ?? 0) + 1);
  if (!istBlitzer(aktion) && !(aktion === 'offence' && istBlitzer(zusatz))) return;
  if (orte.some(([a, b]) => Math.hypot(a - x, b - y) < 40)) return;
  orte.push([Math.round(x), Math.round(y)]);
};

// 1) frei gesetzte Auslöser auf der Karte
for (const t of karte.triggers) {
  for (const [aktion, werte] of t.actions) merken(String(aktion), t.x, t.y, werte);
}

// 2) Auslöser, die fest in Kreuzungen und Bauteilen stecken
const knoten = new Map(karte.nodes.map(n => [n.uid, n]));
const bauteile = new Map(karte.prefabDescriptions.map(p => [p.token, p]));
for (const teil of karte.prefabs) {
  const beschreibung = bauteile.get(teil.token);
  if (!beschreibung) continue;
  for (const tp of beschreibung.triggerPoints) {
    const [x, y] = toMapPosition([tp.x, tp.y], teil, beschreibung, knoten);
    merken(String(tp.action), x, y);
  }
}

// Bushaltestellen: freie Haltestellen und Busbahnhöfe in Bauteilen
const extra = (globalThis as any).__extra ?? { bus: [], objekte: [] };
const halte: { x: number; z: number; stadt: string; art: string }[] = extra.bus.map(
  (b: { x: number; z: number; stadt: string }) => ({
    x: Math.round(b.x), z: Math.round(b.z), stadt: b.stadt, art: 'halt',
  }),
);
for (const teil of karte.prefabs) {
  const beschreibung = bauteile.get(teil.token);
  for (const punkt of beschreibung?.spawnPoints ?? []) {
    if (punkt.type !== 18) continue; // 18 = Busbahnhof
    const [x, y] = toMapPosition([punkt.x, punkt.y], teil, beschreibung!, knoten);
    halte.push({ x: Math.round(x), z: Math.round(y), stadt: '', art: 'bahnhof' });
  }
}

const zaehlen = (namen: string[]) => {
  const n = new Map<string, number>();
  for (const name of namen) n.set(name, (n.get(name) ?? 0) + 1);
  return [...n].sort().map(([a, b]) => `${a}: ${b}`);
};
const liste = (m: Map<string, number>) => [...m].sort().map(([a, n]) => `${a}: ${n}`);

fs.writeFileSync(path.join(ziel!, 'blitzer_fest.json'), JSON.stringify(orte));
fs.writeFileSync(path.join(ziel!, 'bushalte.json'), JSON.stringify(halte));
fs.writeFileSync(
  path.join(ziel!, 'blitzer_aktionen.txt'),
  [
    '== Auslöser', ...liste(aktionen),
    '== Werte bei offence', ...liste(parameter),
    '== Schilder und Modelle mit cam/radar/speed',
    ...zaehlen(extra.objekte.map((o: { token: string }) => o.token)),
    '== Haltestellen', `frei: ${extra.bus.length}`, `gesamt: ${halte.length}`,
  ].join('\n'),
);
console.log(`\nFERTIG: ${orte.length} Blitzer und ${halte.length} Haltestellen gefunden.`);
