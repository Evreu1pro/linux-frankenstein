// Writes a bootable USB disk image from ready-made parts. Pure JavaScript,
// no dependencies: runs in the browser and in Node. Output is a stream, so
// large images never have to fit in memory.
//
// Layout: MBR (GRUB boot code) | GRUB core | one FAT32 partition.
// Old PCs (BIOS) start through the MBR, newer PCs (UEFI) through
// EFI/BOOT/BOOTX64.EFI on the FAT32 partition.

const SECTOR = 512;
const PART_START = 2048;           // sectors, 1 MiB alignment
const RESERVED = 32;
const MIN_CLUSTERS = 65536;        // below 65525 the volume would be FAT16
const MAX_FILE = 0xffffffff;       // FAT32 limit, 4 GiB - 1
const CHUNK = 1 << 20;

const enc = new TextEncoder();

/** A file part. `stream` returns an async iterable of Uint8Array. */
export function bytesFile(path, bytes) {
  const data = typeof bytes === "string" ? enc.encode(bytes) : bytes;
  return { path, size: data.length, stream: async function* () { yield data; } };
}

const isShort = (name) => /^[A-Z0-9_-]{1,8}(\.[A-Z0-9_-]{1,3})?$/.test(name);

function shortName(name, used) {
  const pack = (b, e) => (b.padEnd(8) + e.padEnd(3));
  if (isShort(name)) {
    const [b, e = ""] = name.split(".");
    const s = pack(b, e);
    if (used.has(s)) throw new Error(`Duplicate name: ${name}`);
    used.add(s);
    return s;
  }
  const dot = name.lastIndexOf(".");
  const clean = (s) => s.toUpperCase().replace(/[^A-Z0-9_-]/g, "");
  const base = clean(dot > 0 ? name.slice(0, dot) : name) || "FILE";
  const ext = clean(dot > 0 ? name.slice(dot + 1) : "").slice(0, 3);
  for (let i = 1; i < 100000; i++) {
    const tail = "~" + i;
    const s = pack(base.slice(0, 8 - tail.length) + tail, ext);
    if (!used.has(s)) { used.add(s); return s; }
  }
  throw new Error("Too many similar names");
}

function longEntries(name, short) {
  let sum = 0;
  for (let i = 0; i < 11; i++) sum = (((sum & 1) << 7) + (sum >> 1) + short.charCodeAt(i)) & 0xff;
  const units = Array.from({ length: name.length }, (_, i) => name.charCodeAt(i));
  const count = Math.ceil(units.length / 13);
  if (units.length < count * 13) units.push(0);
  while (units.length < count * 13) units.push(0xffff);
  const slots = [1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30];
  const out = [];
  for (let n = count; n >= 1; n--) {
    const e = new Uint8Array(32), v = new DataView(e.buffer);
    e[0] = n | (n === count ? 0x40 : 0);
    e[11] = 0x0f;
    e[13] = sum;
    slots.forEach((o, i) => v.setUint16(o, units[(n - 1) * 13 + i], true));
    out.push(e);
  }
  return out;
}

const FAT_DATE = ((2027 - 1980) << 9) | (1 << 5) | 1; // fixed: same input, same image

function dirEntry(short, attr, cluster, size) {
  const e = new Uint8Array(32), v = new DataView(e.buffer);
  for (let i = 0; i < 11; i++) e[i] = short.charCodeAt(i);
  e[11] = attr;
  v.setUint16(16, FAT_DATE, true);
  v.setUint16(18, FAT_DATE, true);
  v.setUint16(24, FAT_DATE, true);
  v.setUint16(20, cluster >>> 16, true);
  v.setUint16(26, cluster & 0xffff, true);
  v.setUint32(28, size, true);
  return e;
}

function checkPath(path) {
  const parts = path.split("/");
  for (const p of parts) {
    if (!p || p === "." || p === ".." || p.length > 120 || !/^[A-Za-z0-9._+-]+$/.test(p) || p.endsWith("."))
      throw new Error(`Unsupported path: ${path}`);
  }
  return parts;
}

/**
 * Plan the image. Returns { size, stream() }.
 * files: [{ path, size, stream }]; bootImg: GRUB boot.img (512 bytes);
 * coreImg: GRUB i386-pc core image; freeBytes: extra free space on the stick.
 */
export function planUsbImage({ files, bootImg, coreImg, label = "FRANKEN", diskId = 0x464b4e31, freeBytes = 64 << 20 }) {
  if (bootImg.length !== SECTOR) throw new Error("boot.img must be 512 bytes");
  if (coreImg.length > (PART_START - 1) * SECTOR) throw new Error("GRUB core image is too large");

  // Directory tree. FAT names are case-insensitive, so compare that way.
  const root = { dirs: new Map(), files: [], parent: null };
  const seen = new Set();
  for (const f of files) {
    const parts = checkPath(f.path);
    if (!Number.isSafeInteger(f.size) || f.size < 0) throw new Error(`Unknown size: ${f.path}`);
    if (f.size > MAX_FILE) throw new Error(`File is larger than 4 GB: ${f.path}`);
    if (seen.has(f.path.toLowerCase())) throw new Error(`Duplicate file: ${f.path}`);
    seen.add(f.path.toLowerCase());
    let d = root;
    for (const p of parts.slice(0, -1)) {
      const key = p.toLowerCase();
      if (!d.dirs.has(key)) d.dirs.set(key, { name: p, dirs: new Map(), files: [], parent: d });
      d = d.dirs.get(key);
    }
    d.files.push({ name: parts.at(-1), src: f });
  }

  const total = files.reduce((s, f) => s + f.size, 0);
  const spc = total + freeBytes > 7 * 2 ** 30 ? 32 : 8; // sectors per cluster
  const clusterBytes = spc * SECTOR;

  // Names first, then clusters: directories, then files, all contiguous.
  const dirs = [];
  (function walk(d) {
    const used = new Set();
    d.names = [
      ...[...d.dirs.values()].map((x) => ({ name: x.name, dir: x })),
      ...d.files.map((x) => ({ name: x.name, file: x })),
    ].map((x) => {
      const short = shortName(x.name, used);
      return { ...x, short, lfn: isShort(x.name) ? [] : longEntries(x.name, short) };
    });
    const entries = d.names.reduce((s, x) => s + x.lfn.length + 1, d.parent ? 2 : 1);
    d.clusters = Math.ceil((entries * 32) / clusterBytes);
    dirs.push(d);
    for (const x of d.dirs.values()) walk(x);
  })(root);

  let next = 2;
  const chains = [];
  const take = (n) => { const c = next; next += n; if (n) chains.push([c, n]); return n ? c : 0; };
  for (const d of dirs) d.cluster = take(d.clusters);
  const order = [];
  for (const d of dirs) for (const x of d.files) { x.clusters = Math.ceil(x.src.size / clusterBytes); x.cluster = take(x.clusters); order.push(x); }

  const usedClusters = next - 2;
  const clusters = Math.max(MIN_CLUSTERS, usedClusters + Math.ceil(freeBytes / clusterBytes));
  const fatSectors = Math.ceil(((clusters + 2) * 4) / SECTOR);
  const partSectors = RESERVED + 2 * fatSectors + clusters * spc;
  if (PART_START + partSectors > 0xffffffff) throw new Error("Image is too large");
  const size = (PART_START + partSectors) * SECTOR;

  function mbr() {
    const b = new Uint8Array(SECTOR), v = new DataView(b.buffer);
    b.set(bootImg.subarray(0, 440));
    b[0x66] = 0x90; b[0x67] = 0x90; // same fix grub-install applies for hard disks and sticks
    v.setUint32(440, diskId, true);
    b[446] = 0x80;
    b.set([0xfe, 0xff, 0xff], 447);
    b[450] = 0x0c; // FAT32, LBA
    b.set([0xfe, 0xff, 0xff], 451);
    v.setUint32(454, PART_START, true);
    v.setUint32(458, partSectors, true);
    b[510] = 0x55; b[511] = 0xaa;
    return b;
  }

  function reserved() {
    const b = new Uint8Array(RESERVED * SECTOR), v = new DataView(b.buffer);
    const text = (o, s, n) => b.set(enc.encode(s.padEnd(n).slice(0, n)), o);
    b.set([0xeb, 0x58, 0x90]);
    text(3, "MSWIN4.1", 8);
    v.setUint16(11, SECTOR, true);
    b[13] = spc;
    v.setUint16(14, RESERVED, true);
    b[16] = 2;
    b[21] = 0xf8;
    v.setUint16(24, 63, true);
    v.setUint16(26, 255, true);
    v.setUint32(28, PART_START, true);
    v.setUint32(32, partSectors, true);
    v.setUint32(36, fatSectors, true);
    v.setUint32(44, 2, true);
    v.setUint16(48, 1, true);
    v.setUint16(50, 6, true);
    b[64] = 0x80;
    b[66] = 0x29;
    v.setUint32(67, diskId, true);
    text(71, label, 11);
    text(82, "FAT32", 8);
    b[510] = 0x55; b[511] = 0xaa;
    v.setUint32(512, 0x41615252, true);
    v.setUint32(512 + 484, 0x61417272, true);
    v.setUint32(512 + 488, clusters - usedClusters, true);
    v.setUint32(512 + 492, next, true);
    b[512 + 510] = 0x55; b[512 + 511] = 0xaa;
    b.copyWithin(6 * SECTOR, 0, 2 * SECTOR);
    return b;
  }

  function fat() {
    const b = new Uint8Array(fatSectors * SECTOR), v = new DataView(b.buffer);
    v.setUint32(0, 0x0ffffff8, true);
    v.setUint32(4, 0x0fffffff, true);
    for (const [start, n] of chains)
      for (let i = 0; i < n; i++) v.setUint32((start + i) * 4, i === n - 1 ? 0x0fffffff : start + i + 1, true);
    return b;
  }

  function directory(d) {
    const b = new Uint8Array(d.clusters * clusterBytes);
    let o = 0;
    const put = (e) => { b.set(e, o); o += 32; };
    if (d.parent) {
      put(dirEntry(".".padEnd(11), 0x10, d.cluster, 0));
      put(dirEntry("..".padEnd(11), 0x10, d.parent.parent ? d.parent.cluster : 0, 0));
    } else put(dirEntry(label.padEnd(11).slice(0, 11), 0x08, 0, 0));
    for (const x of d.names) {
      x.lfn.forEach(put);
      put(x.dir ? dirEntry(x.short, 0x10, x.dir.cluster, 0) : dirEntry(x.short, 0x20, x.file.cluster, x.file.src.size));
    }
    return b;
  }

  async function* zeros(n) {
    const z = new Uint8Array(Math.min(n, CHUNK));
    for (; n > 0; n -= z.length) yield n >= z.length ? z : z.subarray(0, n);
  }

  async function* stream() {
    yield mbr();
    yield coreImg;
    yield* zeros((PART_START - 1) * SECTOR - coreImg.length);
    yield reserved();
    const table = fat();
    yield table;
    yield table;
    for (const d of dirs) yield directory(d);
    for (const x of order) {
      let got = 0;
      for await (const chunk of x.src.stream()) { got += chunk.length; if (got > x.src.size) break; yield chunk; }
      if (got !== x.src.size) throw new Error(`Incomplete download: ${x.src.path}`);
      yield* zeros(x.clusters * clusterBytes - got);
    }
    yield* zeros((clusters - usedClusters) * clusterBytes);
  }

  return { size, stream };
}

/** Standard file set for a Frankenstein stick: loader, kernel, chosen layers. */
export function stickFiles({ boot, layers, name = "Frankenstein" }) {
  if (!/^[\w .-]{1,40}$/.test(name)) throw new Error("Unsupported system name");
  const options = "boot=live module=frankenstein noeject console=ttyS0,115200 console=tty0";
  const cfg = [
    "search --no-floppy --file --set=root /live/frankenstein.module",
    "set timeout=3",
    "set default=0",
    `menuentry "Start ${name} (nothing is written to your disk)" {`,
    `  linux /live/vmlinuz ${options}`,
    "  initrd /live/initrd.img",
    "}",
    `menuentry "Start ${name}, safe graphics" {`,
    `  linux /live/vmlinuz ${options} nomodeset`,
    "  initrd /live/initrd.img",
    "}",
    "",
  ].join("\n");
  return [
    { ...boot.shim, path: "EFI/BOOT/BOOTX64.EFI" },
    { ...boot.grub, path: "EFI/BOOT/grubx64.efi" },
    { ...boot.mok, path: "EFI/BOOT/mmx64.efi" },
    bytesFile("EFI/debian/grub.cfg", cfg),
    { ...boot.kernel, path: "live/vmlinuz" },
    { ...boot.initrd, path: "live/initrd.img" },
    bytesFile("live/frankenstein.module", layers.map((l) => l.path.split("/").at(-1)).join("\n") + "\n"),
    ...layers,
  ];
}
