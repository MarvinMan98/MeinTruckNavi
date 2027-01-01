// Ergänzt den Parser: Bushaltestellen und mögliche Blitzer-Objekte, die er
// sonst verwirft, werden zusätzlich gesammelt. Ein früher eingefügter Block
// wird dabei ersetzt, mehrfaches Ausführen schadet also nicht.
import fs from 'node:fs';

const datei = 'packages/clis/parser/game-files/sector-parser.ts';
const text = fs.readFileSync(datei, 'utf8').replace(/\r\n/g, '\n');
const stelle = /(\.map\(ri => \{\n)[\s\S]*?([ \t]*switch \(ri\.version\) \{\n[ \t]*case ItemType\.Road:)/;
if (!stelle.test(text)) throw new Error('Stelle im Parser nicht gefunden');

const sammeln = `        {
          const r = ri as any;
          const g = globalThis as any;
          const extra = (g.__extra ??= { bus: [], objekte: new Map(), szenen: new Map(), knoten: new WeakMap() });
          const art =
            r.version === ItemType.BusStop ? 'bus'
            : r.version === ItemType.Sign ? 'schild'
            : r.version === ItemType.Model ? 'modell'
            : r.version === ItemType.Prefab ? 'bauteil'
            : r.version === ItemType.TrafficRule ? 'regel'
            : r.version === ItemType.Cutscene ? 'szene'
            : undefined;
          if (art) {
            // Objekte haben keine eigene Position, sie hängen an einem Knoten
            let nachUid = extra.knoten.get(sector);
            if (!nachUid) {
              nachUid = new Map(sector.nodes.map((n: any) => [n.uid, n]));
              extra.knoten.set(sector, nachUid);
            }
            const knoten = nachUid.get(r.nodeUid ?? r.nodeUids?.[0]);
            if (knoten) {
              const x = knoten.pos[0] / 256;
              const z = knoten.pos[2] / 256;
              if (art === 'bus') extra.bus.push({ x, z, stadt: String(r.cityName) });
              else if (art === 'szene') extra.szenen.set(String(r.uid), [x, z]);
              else {
                const name = art + ' ' + String(r.ruleId ?? r.token);
                let orte = extra.objekte.get(name);
                if (!orte) extra.objekte.set(name, (orte = []));
                orte.push(Math.round(x), Math.round(z));
              }
            }
          }
        }
`;
fs.writeFileSync(datei, text.replace(stelle, (_, a, b) => a + sammeln + b));
