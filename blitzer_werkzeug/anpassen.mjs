// Ergänzt den Parser: Bushaltestellen und mögliche Blitzer-Objekte, die er
// sonst verwirft, werden zusätzlich gesammelt. Mehrfaches Ausführen schadet nicht.
import fs from 'node:fs';

const datei = 'packages/clis/parser/game-files/sector-parser.ts';
let text = fs.readFileSync(datei, 'utf8');
if (!text.includes('__extra')) {
  const stelle = 'switch (ri.version) {\n          case ItemType.Road:';
  text = text.replace(/\r\n/g, '\n');
  if (!text.includes(stelle)) throw new Error('Stelle im Parser nicht gefunden');
  const sammeln = `{
          const r = ri as any;
          const extra = ((globalThis as any).__extra ??= { bus: [], objekte: [] });
          const istBus = r.version === ItemType.BusStop;
          if (
            istBus ||
            ((r.version === ItemType.Sign || r.version === ItemType.Model) &&
              /cam|radar|speed/i.test(String(r.token)))
          ) {
            // Objekte haben keine eigene Position, sie hängen an einem Knoten
            const knoten = sector.nodes.find((n: any) => n.uid === r.nodeUid);
            if (knoten) {
              const ort = { x: knoten.pos[0] / 256, z: knoten.pos[2] / 256 };
              if (istBus) extra.bus.push({ ...ort, stadt: String(r.cityName) });
              else extra.objekte.push({ ...ort, token: String(r.token) });
            }
          }
        }
        `;
  fs.writeFileSync(datei, text.replace(stelle, sammeln + stelle));
}
