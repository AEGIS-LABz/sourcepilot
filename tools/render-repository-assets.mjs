import fs from 'node:fs/promises';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const require = createRequire(path.join(root, 'apps/web/package.json'));
const sharp = require('sharp');
const out = path.join(root, 'assets/readme');
await fs.mkdir(out, { recursive: true });
const logo = await fs.readFile(path.join(root, 'apps/web/public/brand/supply-links.svg'), 'utf8');
const mark = logo.slice(logo.indexOf('>') + 1, logo.lastIndexOf('</svg>')).replaceAll('#C8E66B', '#B9FF66');
const ink = '#14251E', panel = '#20362C', white = '#F7F8F3', muted = '#B0C5B6';
const lime = '#B9FF66', cyan = '#74EAD5', border = '#3B5446';
const font = 'Inter, Segoe UI, Arial, sans-serif';
const esc = value => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;');
const text = (x, y, value, size = 16, fill = white, weight = 400, extra = '') =>
  '<text x="' + x + '" y="' + y + '" font-size="' + size + '" fill="' + fill + '" font-weight="' + weight + '" ' + extra + '>' + esc(value) + '</text>';
const rect = (x, y, w, h, fill, stroke = 'none', radius = 16, extra = '') =>
  '<rect x="' + x + '" y="' + y + '" width="' + w + '" height="' + h + '" rx="' + radius + '" fill="' + fill + '" stroke="' + stroke + '" ' + extra + '/>';
const svg = (w, h, body, defs = '') =>
  '<svg xmlns="http://www.w3.org/2000/svg" width="' + w + '" height="' + h + '" viewBox="0 0 ' + w + ' ' + h + '">' + defs + '<g font-family="' + font + '">' + body.join('') + '</g></svg>';
const defs = '<defs>' +
  '<pattern id="grid" width="40" height="40" patternUnits="userSpaceOnUse"><path d="M40 0H0V40" fill="none" stroke="#B9FF66" stroke-opacity=".035"/></pattern>' +
  '<radialGradient id="halo"><stop stop-color="#B9FF66" stop-opacity=".19"/><stop offset="1" stop-color="#B9FF66" stop-opacity="0"/></radialGradient>' +
  '<linearGradient id="beam"><stop stop-color="#B9FF66"/><stop offset=".72" stop-color="#74EAD5"/><stop offset="1" stop-color="#74EAD5" stop-opacity="0"/></linearGradient>' +
  '<filter id="glow" x="-100%" y="-100%" width="300%" height="300%"><feGaussianBlur stdDeviation="7"/></filter>' +
  '</defs>';
const chip = (x, y, w, label, accent = lime) => rect(x, y, w, 32, panel, border, 8) + text(x + 14, y + 21, label, 11, accent, 600, 'letter-spacing="1.2"');

const hero = svg(1200, 580, [
  rect(0, 0, 1200, 580, ink, 'none', 24),
  rect(800, 0, 400, 580, 'url(#grid)', 'none', 0),
  '<circle cx="1003" cy="264" r="230" fill="url(#halo)"/>',
  '<path d="M824 0V580" fill="none" stroke="' + border + '" stroke-opacity=".45"/>',
  '<path d="M65 41H394" stroke="url(#beam)" stroke-width="2"/>',
  text(64, 81, 'B2B PROCUREMENT INTELLIGENCE', 12, lime, 700, 'letter-spacing="3"'),
  text(59, 231, 'Source', 108, white, 750, 'letter-spacing="-6"'),
  text(386, 231, 'Pilot', 108, lime, 500, 'letter-spacing="-6"'),
  text(64, 294, 'Turn a parts list into a purchasing plan.', 29, white, 550, 'letter-spacing="-.7"'),
  text(64, 337, 'Real supplier data. Exact quantities. Evidence you can inspect.', 18, muted),
  chip(64, 382, 156, 'SCRAPINGDOG'),
  chip(232, 382, 101, 'GEMINI', cyan),
  chip(345, 382, 192, 'OR-TOOLS CP-SAT'),
  rect(861, 125, 278, 310, panel, border, 24),
  '<path d="M882 126H1002" stroke="' + lime + '" stroke-opacity=".45" stroke-width="2"/>',
  '<g transform="translate(909 176) scale(2.85)" fill="none">' + mark + '</g>',
  '<circle cx="896" cy="397" r="4" fill="' + lime + '"/>',
  text(909, 401, 'DISCOVER / VERIFY / DECIDE', 11, muted, 500, 'letter-spacing=".7"'),
  '<path d="M1139 278h34v-77" stroke="' + cyan + '" stroke-opacity=".32" fill="none"/>',
  '<circle cx="1173" cy="201" r="3" fill="' + cyan + '"/>',
  '<path d="M64 481H1136" stroke="' + border + '"/>',
  text(64, 530, 'BY SARVESH SEHRA', 12, muted, 500, 'letter-spacing="1.5"'),
  text(1136, 530, 'BUILT FOR THE SCRAPINGDOG HACKATHON', 11, muted, 500, 'text-anchor="end" letter-spacing="1.1"'),
  '<path d="M24 577H1176" stroke="url(#beam)" stroke-width="3"/>',
], defs);

const pillars = [
  ['01 / EVIDENCE', 'Source-linked offers', 'Inspect where each offer came from.', lime],
  ['02 / QUANTITIES', 'Exact order quantities', 'Compare what each price actually buys.', cyan],
  ['03 / BUYER CONTROL', 'Decisions you can review', 'Keep missing evidence and approval visible.', lime],
];
const decision = svg(1200, 192, [
  rect(0, 0, 1200, 192, ink, 'none', 20),
  ...pillars.map((p, i) => {
    const x = 32 + 394 * i;
    return rect(x, 24, 348, 144, panel, border, 12) +
      '<path d="M' + (x + 20) + ' 25h68" stroke="' + p[3] + '" stroke-width="2"/>' +
      text(x + 20, 59, p[0], 10, p[3], 700, 'letter-spacing="1.6"') +
      text(x + 20, 97, p[1], 22, white, 650, 'letter-spacing="-.4"') +
      text(x + 20, 129, p[2], 13, muted);
  }),
]);

const steps = [
  { title: 'Review the need', lines: ['Text, BOM or quotation', 'Quantities and hard specs', 'Budget and supplier limits'], tag: 'GEMINI + BUYER' },
  { title: 'Retrieve the evidence', lines: ['Search and resolve URLs', 'Fetch pages or product JSON', 'Preserve source observations'], tag: 'SCRAPINGDOG' },
  { title: 'Check the offer', lines: ['Convert explicit pack sizes', 'Reject incompatible variants', 'Calculate money in paise'], tag: 'DETERMINISTIC ENGINES' },
  { title: 'Compare and decide', lines: ['Solve supplier combinations', 'Inspect carts and unknowns', 'Review drafts and exports'], tag: 'CP-SAT + BUYER' },
];
const architecture = svg(1200, 470, [
  rect(0, 0, 1200, 470, ink, 'none', 20),
  text(48, 59, 'From a requirement to a reviewable cart', 31, white, 700, 'letter-spacing="-.8"'),
  text(48, 93, 'Scrapingdog retrieves. SourcePilot interprets, validates and optimises.', 17, muted),
  ...steps.map((s, i) => {
    const x = 48 + i * 284, accent = i === 1 ? lime : cyan;
    return rect(x, 140, 252, 248, panel, i === 1 ? lime : border, 16) +
      text(x + 22, 178, '0' + (i + 1), 14, accent, 700) +
      text(x + 22, 219, s.title, 20, white, 700) +
      s.lines.map((line, j) => text(x + 22, 259 + j * 27, line, 14, muted)).join('') +
      '<path d="M' + (x + 22) + ' 345h208" stroke="' + border + '"/>' +
      text(x + 22, 369, s.tag, 10, accent, 700, 'letter-spacing="1"');
  }),
  ...[0, 1, 2].map(i => '<path d="M' + (309 + i * 284) + ' 262h15m-5-5 5 5-5 5" fill="none" stroke="' + cyan + '" stroke-width="2" stroke-linecap="round"/>'),
  text(48, 435, 'Supabase persistence and revision checks span the workflow. Missing evidence stays explicit.', 13, muted),
]);

const button = (label, bright) => svg(240, 52, [
  rect(1, 1, 238, 50, bright ? lime : ink, bright ? lime : border, 12),
  text(22, 33, label, 15, bright ? ink : white, 700),
  '<path d="M207 20h12v12m0-12-13 13" fill="none" stroke="' + (bright ? ink : cyan) + '" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
]);
for (const [name, source] of [
  ['hero', hero], ['architecture', architecture], ['decision-layer', decision],
  ['open-app', button('Open live app', true)], ['judge-guide', button('Judge walkthrough', false)],
]) {
  await fs.writeFile(path.join(out, name + '.svg'), source);
  await sharp(Buffer.from(source)).png().toFile(path.join(out, name + '.png'));
}
await sharp(Buffer.from(hero)).resize(1280, 640, { fit: 'contain', background: ink }).png().toFile(path.join(out, 'social-preview.png'));
console.log('Rendered repository hero, decision cards, architecture, buttons and social preview.');
