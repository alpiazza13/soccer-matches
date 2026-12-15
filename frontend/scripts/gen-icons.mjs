// Builds the app's icons from one source picture (#77):
//   app/favicon.ico    16, 32 and 48 px, round (browsers that ask for /favicon.ico)
//   app/icon.png       192 px, round (the browser tab)
//   app/apple-icon.png 180 px, square on white (iPhone home screen; iOS fills transparency with black)
// Next.js turns these files into <link rel="icon"> / <link rel="apple-touch-icon"> tags.
//
// sharp is an optional dependency of Next.js, normally in node_modules; if it's missing:
//   npm install --no-save sharp@0.34   (changes neither package.json nor the lockfile)
//
// Usage, from frontend/: node scripts/gen-icons.mjs <source.png> [left top size]
// The optional crop (in source pixels) picks the square to keep; the default fits
// the 1000x1214 headshot the icons were made from.
import { writeFile } from 'node:fs/promises';
import sharp from 'sharp';

const [source, left = '160', top = '155', size = '680'] = process.argv.slice(2);
if (!source) {
  console.error('Usage: node scripts/gen-icons.mjs <source.png> [left top size]');
  process.exit(1);
}

const crop = { left: Number(left), top: Number(top), width: Number(size), height: Number(size) };
const square = (px) => sharp(source).extract(crop).resize(px, px);

async function round(px) {
  const mask = Buffer.from(
    `<svg width="${px}" height="${px}"><circle cx="${px / 2}" cy="${px / 2}" r="${px / 2}"/></svg>`,
  );
  return square(px)
    .ensureAlpha()
    .composite([{ input: mask, blend: 'dest-in' }])
    .png()
    .toBuffer();
}

// An .ico file holding PNG images: a 6-byte header, a 16-byte entry per image, then the images.
function ico(images) {
  const header = Buffer.alloc(6);
  header.writeUInt16LE(1, 2); // type: icon
  header.writeUInt16LE(images.length, 4);
  let offset = 6 + 16 * images.length;
  const entries = images.map(({ px, data }) => {
    const entry = Buffer.alloc(16);
    entry.writeUInt8(px % 256, 0); // width (0 means 256)
    entry.writeUInt8(px % 256, 1); // height
    entry.writeUInt16LE(1, 4); // colour planes
    entry.writeUInt16LE(32, 6); // bits per pixel
    entry.writeUInt32LE(data.length, 8);
    entry.writeUInt32LE(offset, 12);
    offset += data.length;
    return entry;
  });
  return Buffer.concat([header, ...entries, ...images.map(({ data }) => data)]);
}

const icoSizes = [16, 32, 48];
const icoImages = await Promise.all(icoSizes.map(async (px) => ({ px, data: await round(px) })));
await writeFile('app/favicon.ico', ico(icoImages));
await writeFile('app/icon.png', await round(192));
await writeFile(
  'app/apple-icon.png',
  await square(180).flatten({ background: '#ffffff' }).png().toBuffer(),
);
console.log('Wrote app/favicon.ico, app/icon.png and app/apple-icon.png');
