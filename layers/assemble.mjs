// Command line twin of the browser assembler, used by the automated tests.
// node layers/assemble.mjs <layers-dir> <out.img> [layer ...]
import { createReadStream, createWriteStream, readFileSync, statSync } from "node:fs";
import { createHash } from "node:crypto";
import { join } from "node:path";
import { Readable } from "node:stream";
import { pipeline } from "node:stream/promises";
import { planUsbImage, stickFiles } from "../web/js/image/usb-image.js";

const [dir, out, ...wanted] = process.argv.slice(2);
const index = JSON.parse(readFileSync(join(dir, "index.json"), "utf8"));
const file = (name, path = name) => ({ path, size: statSync(join(dir, name)).size, stream: () => createReadStream(join(dir, name), { highWaterMark: 1 << 20 }) });
const names = ["base", ...wanted];
const layers = names.map((n) => {
  const l = index.layers.find((x) => x.name === n);
  if (!l) throw new Error(`Unknown layer: ${n}`);
  return file(l.file, "live/" + l.file);
});
const b = index.boot;
const plan = planUsbImage({
  bootImg: new Uint8Array(readFileSync(join(dir, b.bootImg))),
  coreImg: new Uint8Array(readFileSync(join(dir, b.coreImg))),
  files: stickFiles({ boot: { shim: file(b.shim), grub: file(b.grub), mok: file(b.mok), kernel: file(b.kernel), initrd: file(b.initrd) }, layers }),
});
const hash = createHash("sha256");
await pipeline(Readable.from((async function* () { for await (const c of plan.stream()) { hash.update(c); yield c; } })()), createWriteStream(out));
if (statSync(out).size !== plan.size) throw new Error("Image size does not match the plan");
console.log(JSON.stringify({ out, size: plan.size, sha256: hash.digest("hex"), layers: names }));
