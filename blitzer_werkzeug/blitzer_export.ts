// Liest alle festen Blitzer aus den Spieldateien. Nutzt den Parser von
// TruckSim Maps (github.com/truckermudgeon/maps, GPL-3.0).
// Aufruf: tsx blitzer_export.ts <Spielordner> <Zielordner>
import { toMapPosition } from '@truckermudgeon/map/prefabs';
import fs from 'node:fs';
import path from 'node:path';
import { CombinedEntries } from './game-files/combined-entries';
import { parseMapFiles } from './game-files/map-files-parser';
import { ScsArchive } from './game-files/scs-archive';

const [spiel, ziel] = process.argv.slice(2);
const dateien = fs
  .readdirSync(spiel!)
  .filter(n => n.endsWith('.scs'))
  .map(n => path.join(spiel!, n));

const ergebnis = parseMapFiles(dateien, { includeDlc: true, mode: 'all' });
if (ergebnis.data !== 'all') throw new Error('keine Kartendaten');
const karte = ergebnis.mapData;

const istBlitzer = (text: string) => /speed_?cam|radar/i.test(text);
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
const extra = (globalThis as any).__extra ?? { bus: [], objekte: new Map(), szenen: new Map() };
const halte: { x: number; z: number; stadt: string; art: string; id?: string }[] = extra.bus.map(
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

// Aussichtspunkte und Sehenswürdigkeiten sind ebenfalls Busziele. Das Fotoalbum
// ordnet ihrer Kennung die Objekte auf der Karte zu.
const punkte: string[] = [];
const archive: ScsArchive[] = [];
let eintraege: CombinedEntries | undefined;
try {
  archive.push(...dateien
    .filter(n => /^(base|base_map|base_share|core|def|locale|version|dlc.*)\.scs$/.test(path.basename(n)))
    .map(n => new ScsArchive(n, path.basename(n))));
  eintraege = new CombinedEntries(archive);
  for (const name of eintraege.directories.get('def/photo_album')?.files ?? []) {
    if (!/^(viewpoints|landmarks).*\.su?ii?$/.test(name)) continue;
    const inhalt = eintraege.files.get(`def/photo_album/${name}`)?.read().toString('utf8') ?? '';
    for (const [, einheit, rumpf] of inhalt.matchAll(/^\s*\w+\s*:\s*(album\.(?:viewpoints|landmarks)\.\w+)\s*\{([^}]*)\}/gm)) {
      const [, typ, id] = einheit!.split('.');
      for (const [, uid] of rumpf!.matchAll(/objects_uid\s*\[\d*\]\s*:\s*(\w+)/g)) {
        const stelle = extra.szenen.get(String(BigInt(uid!)));
        if (!stelle) continue;
        const [x, z] = stelle;
        // Gehalten wird an der Haltestelle beim Aussichtspunkt, falls es eine gibt
        const abstand = (h: { x: number; z: number }) => Math.hypot(h.x - x, h.z - z);
        const nah = halte.filter(h => h.art === 'halt' && !h.id).sort((a, b) => abstand(a) - abstand(b))[0];
        const ziel = nah && abstand(nah) < 200 ? nah : { x, z };
        halte.push({ x: Math.round(ziel.x), z: Math.round(ziel.z), stadt: '', art: 'punkt', id: id! });
        punkte.push(`${typ} ${id}: ${Math.round(ziel.x)} ${Math.round(ziel.z)} | ${ziel === nah ? `Haltestelle ${Math.round(abstand(nah))} entfernt` : 'keine Haltestelle daneben'}`);
        break;
      }
    }
  }
} catch (fehler) {
  punkte.push(`Fehler bei der Suche: ${fehler}`);
}

// Nur wirkliche Blitzergeräte, erkannt am Modell. Nicht dazu gehören Warnschilder,
// Maut-, Grenz- und Baustellenkameras, Wetter- und Militärradar oder Attrappen.
const istEchterBlitzer = (rumpf: string) => {
  const modell = /model_desc\s*:\s*"([^"]+)"/.exec(rumpf)?.[1] ?? '';
  const datei = modell.split('/').pop() ?? '';
  const geraet = /\/speedcamera\//i.test(modell) || /category\s*:\s*"speedcamera"/i.test(rumpf);
  return geraet && !/sign|warning|fake/i.test(datei) && !/shoulder_free/i.test(rumpf);
};

// Blitzer als Objekt: In den Definitionsdateien steht zu jedem Kürzel der
// Modellname. Dort wird nach Blitzern gesucht.
const objekte: Map<string, number[]> = extra.objekte;
const funde: string[] = [];
try {
  if (!eintraege) throw new Error('Spieldateien nicht lesbar');
  const ordner = ['def/world', 'def'];
  for (const o of ordner) {
    for (const name of eintraege.directories.get(o)?.files ?? []) {
      if (!/\.su?ii?$/.test(name)) continue;
      const inhalt = eintraege.files.get(`${o}/${name}`)?.read().toString('utf8') ?? '';
      for (const [, klasse, einheit, rumpf] of inhalt.matchAll(/^\s*(\w+)\s*:\s*([\w.]+)\s*\{([^}]*)\}/gm)) {
        const alles = `${einheit} ${rumpf}`;
        if (!/speed.?cam|speed.?trap|radar|camera|photo/i.test(alles)) continue;
        const kuerzel = einheit!.split('.').pop()!;
        const art =
          /sign/.test(klasse!) ? 'schild'
          : /model/.test(klasse!) ? 'modell'
          : /prefab/.test(klasse!) ? 'bauteil'
          : /rule/.test(klasse!) ? 'regel'
          : '';
        const stellen = objekte.get(`${art} ${kuerzel}`) ?? [];
        const ausloeser = /trigger/.test(klasse!) ? (aktionen.get(kuerzel) ?? 0) : 0;
        const kurz = rumpf!.replace(/\s+/g, ' ').trim().slice(0, 200);
        funde.push(`${art && istEchterBlitzer(rumpf!) ? '[BLITZER] ' : ''}${name}: ${klasse} ${einheit} | platziert ${stellen.length / 2} | Auslöser ${ausloeser} | ${kurz}`);
        if (art && istEchterBlitzer(rumpf!)) {
          for (let i = 0; i < stellen.length; i += 2) {
            const x = stellen[i]!;
            const z = stellen[i + 1]!;
            if (!orte.some(([p, q]) => Math.hypot(p - x, q - z) < 40)) orte.push([x, z]);
          }
        }
      }
    }
  }
  archive.forEach(x => x.dispose());
} catch (fehler) {
  funde.push(`Fehler bei der Suche: ${fehler}`);
}

const liste = (m: Map<string, number>) => [...m].sort().map(([a, n]) => `${a}: ${n}`);

fs.writeFileSync(path.join(ziel!, 'blitzer_fest.json'), JSON.stringify(orte));
fs.writeFileSync(path.join(ziel!, 'bushalte.json'), JSON.stringify(halte));
fs.writeFileSync(
  path.join(ziel!, 'auslese_protokoll.txt'),
  [
    '== Auslöser', ...liste(aktionen),
    '== Werte bei offence', ...liste(parameter),
    '== Funde in den Definitionsdateien', ...funde.slice(0, 400),
    '== Verkehrsregeln auf der Karte',
    ...[...objekte].filter(([n]) => n.startsWith('regel ')).map(([n, o]) => `${n}: ${o.length / 2}`).sort(),
    '== Aussichtspunkte und Sehenswürdigkeiten', ...punkte,
    '== Haltestellen', `frei: ${extra.bus.length}`, `gesamt: ${halte.length}`,
  ].join('\n'),
);
console.log(`\nFERTIG: ${orte.length} Blitzer und ${halte.length} Haltestellen gefunden.`);
