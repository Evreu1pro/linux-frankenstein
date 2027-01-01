import test from "node:test";
import assert from "node:assert/strict";
import { planUsbImage, bytesFile, stickFiles } from "../../web/js/image/usb-image.js";

const bootImg = new Uint8Array(512).fill(7), coreImg = new Uint8Array(3000).fill(9);
const collect = async (p) => { const a = []; for await (const c of p.stream()) a.push(Buffer.from(c)); return Buffer.concat(a); };

// Independent minimal FAT32 reader.
function read(img) {
  const p = img.readUInt32LE(454) * 512, spc = img[p + 13], res = img.readUInt16LE(p + 14), fs = img.readUInt32LE(p + 36);
  const fat = p + res * 512, data = fat + 2 * fs * 512, cs = spc * 512, out = {};
  const chain = (c) => { const a = []; while (c < 0x0ffffff8) { a.push(img.subarray(data + (c - 2) * cs, data + (c - 1) * cs)); c = img.readUInt32LE(fat + c * 4) & 0x0fffffff; } return Buffer.concat(a); };
  (function dir(c, prefix) {
    const d = chain(c); let long = "";
    for (let o = 0; o < d.length && d[o]; o += 32) {
      if (d[o + 11] === 0x0f) { let s = ""; for (const i of [1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30]) { const u = d.readUInt16LE(o + i); if (!u || u === 0xffff) break; s += String.fromCharCode(u); } long = s + long; continue; }
      const b = d.toString("latin1", o, o + 8).trim(), e = d.toString("latin1", o + 8, o + 11).trim();
      const name = long || (e ? b + "." + e : b); long = "";
      const first = (d.readUInt16LE(o + 20) << 16) | d.readUInt16LE(o + 26);
      if (d[o + 11] & 8 || b[0] === ".") continue;
      if (d[o + 11] & 0x10) dir(first, prefix + name + "/");
      else { const n = d.readUInt32LE(o + 28); out[prefix + name] = n ? chain(first).subarray(0, n) : Buffer.alloc(0); }
    }
  })(2, "");
  return out;
}

test("files survive the round trip, including long names and cluster edges", async () => {
  const files = [["EFI/BOOT/BOOTX64.EFI", 5000], ["live/00-base.squashfs", 4096], ["live/10-wifi.squashfs", 4097], ["live/empty", 0], ["a", 1]]
    .map(([p, n], i) => bytesFile(p, new Uint8Array(n).map((_, k) => (k * 31 + i) & 255)));
  const plan = planUsbImage({ files, bootImg, coreImg, freeBytes: 0 });
  const img = await collect(plan), got = read(img);
  assert.equal(img.length, plan.size);
  assert.deepEqual(Object.keys(got).sort(), files.map((f) => f.path).sort());
  for (const f of files) for await (const c of f.stream()) assert.ok(got[f.path].equals(Buffer.from(c)), f.path);
  assert.equal(img.readUInt16BE(510), 0x55aa);
  assert.ok(img.subarray(512, 3512).every((x) => x === 9));
});

test("directory larger than one cluster", async () => {
  const files = Array.from({ length: 150 }, (_, i) => bytesFile(`live/some-long-file-name-${i}.squashfs`, String(i)));
  const got = read(await collect(planUsbImage({ files, bootImg, coreImg, freeBytes: 0 })));
  assert.equal(Object.keys(got).length, 150);
  assert.equal(got["live/some-long-file-name-149.squashfs"].toString(), "149");
});

test("same input gives the same image", async () => {
  const mk = () => collect(planUsbImage({ files: [bytesFile("x", "1")], bootImg, coreImg, freeBytes: 0 }));
  assert.ok((await mk()).equals(await mk()));
});

test("bad input is refused", async () => {
  const p = (files) => planUsbImage({ files, bootImg, coreImg });
  assert.throws(() => p([bytesFile("../x", "1")]), /path/);
  assert.throws(() => p([bytesFile("A", "1"), bytesFile("a", "2")]), /Duplicate/);
  assert.throws(() => p([{ path: "big", size: 2 ** 32, stream() {} }]), /4 GB/);
  await assert.rejects(collect(p([{ path: "x", size: 10, stream: async function* () { yield new Uint8Array(3); } }])), /Incomplete/);
  const part = bytesFile("p", "1");
  assert.throws(() => stickFiles({ boot: { shim: part, grub: part, mok: part, kernel: part, initrd: part }, layers: [], name: 'x" { reboot }' }), /name/);
});
