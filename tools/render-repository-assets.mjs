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
const mark = logo.slice(logo.indexOf('>') + 1, logo.lastIndexOf('</svg>'));
const font = "Inter, Segoe UI, Arial, sans-serif";
const hero = `<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="560" viewBox="0 0 1200 560">
<defs><pattern id="grid" width="40" height="40" patternUnits="userSpaceOnUse"><path d="M40 0H0V40" fill="none" stroke="#F7F8F3" stroke-opacity=".035"/></pattern></defs>
<rect width="1200" height="560" rx="24" fill="#1B2923"/>
<rect x="780" width="420" height="560" fill="url(#grid)"/>
<path d="M830 0V560" stroke="#F7F8F3" stroke-opacity=".09"/>
<g font-family="${font}">
<text x="64" y="72" font-size="13" font-weight="700" letter-spacing="3" fill="#C8E66B">B2B PROCUREMENT INTELLIGENCE</text>
<text x="58" y="236" font-size="110" font-weight="750" letter-spacing="-6" fill="#F7F8F3">Source<tspan fill="#C8E66B" font-weight="500">Pilot</tspan></text>
<text x="64" y="298" font-size="30" font-weight="550" letter-spacing="-.7" fill="#F7F8F3">Turn a parts list into a purchasing plan.</text>
<text x="64" y="343" font-size="19" fill="#B3C0B4">Real supplier data. Exact quantities. Evidence you can inspect.</text>
<path d="M64 390H736" stroke="#5F7063" stroke-opacity=".55"/>
<text x="64" y="426" font-size="14" letter-spacing="1.3" fill="#C8E66B">SCRAPINGDOG</text>
<text x="223" y="426" font-size="14" fill="#5F7063">/</text>
<text x="250" y="426" font-size="14" letter-spacing="1.3" fill="#DCE3D7">GEMINI</text>
<text x="346" y="426" font-size="14" fill="#5F7063">/</text>
<text x="374" y="426" font-size="14" letter-spacing="1.3" fill="#DCE3D7">OR-TOOLS CP-SAT</text>
<text x="64" y="512" font-size="12" letter-spacing="1.7" fill="#B3C0B4">BY SARVESH SEHRA</text>
<text x="1136" y="512" text-anchor="end" font-size="12" letter-spacing="1.2" fill="#B3C0B4">BUILT FOR THE SCRAPINGDOG HACKATHON</text>
<g transform="translate(885 148) scale(3.25)" fill="none">${mark}</g>
<text x="989" y="397" text-anchor="middle" font-size="13" letter-spacing="1.4" fill="#C8E66B">DISCOVER · VERIFY · DECIDE</text>
</g>
<path d="M24 556H1176" stroke="#C8E66B" stroke-width="4"/>
</svg>`;
const steps = [
  { n:'01', title:'Review the need', lines:['Text, BOM or quotation','Quantities and hard specs','Budget and supplier limits'], tag:'GEMINI + BUYER', dark:false },
  { n:'02', title:'Retrieve the evidence', lines:['Search and resolve URLs','Fetch pages or product JSON','Preserve source observations'], tag:'SCRAPINGDOG', dark:true },
  { n:'03', title:'Check the offer', lines:['Convert explicit pack sizes','Reject incompatible variants','Calculate exact money in paise'], tag:'DETERMINISTIC ENGINES', dark:false },
  { n:'04', title:'Compare and decide', lines:['Solve supplier combinations','Inspect carts and unknowns','Review drafts and exports'], tag:'CP-SAT + BUYER', dark:false },
];
const panels = steps.map((s,i) => { const x = 48 + i*284; const ink=s.dark?'#F7F8F3':'#1B2923';return `<g transform="translate(${x} 140)"><rect width="252" height="248" rx="16" fill="${s.dark?'#263D35':'#FFFFFF'}" stroke="${s.dark?'#263D35':'#DCE3D7'}"/><text x="22" y="38" fill="${s.dark?'#C8E66B':'#5F7063'}" font-size="14" font-weight="700">${s.n}</text><text x="22" y="79" fill="${ink}" font-size="20" font-weight="700">${s.title}</text>${s.lines.map((t,j)=>`<text x="22" y="${119+j*27}" fill="${s.dark?'#DCE3D7':'#5F7063'}" font-size="15">${t}</text>`).join('')}<path d="M22 205H230" stroke="${s.dark?'#5F7063':'#DCE3D7'}"/><text x="22" y="229" fill="${s.dark?'#C8E66B':'#263D35'}" font-size="10" font-weight="700" letter-spacing="1">${s.tag}</text></g>`;}).join('');
const architecture = `<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="470" viewBox="0 0 1200 470"><rect width="1200" height="470" rx="20" fill="#F7F8F3"/><g font-family="${font}"><text x="48" y="59" fill="#1B2923" font-size="31" font-weight="700" letter-spacing="-.8">From a requirement to a reviewable cart</text><text x="48" y="93" fill="#5F7063" font-size="17">Scrapingdog retrieves. SourcePilot interprets, validates and optimises.</text>${panels}${[0,1,2].map(i=>`<path d="M${309+i*284} 262h15m-5-5 5 5-5 5" fill="none" stroke="#5F7063" stroke-width="2" stroke-linecap="round"/>`).join('')}<text x="48" y="435" fill="#5F7063" font-size="13">Supabase persistence and revision checks span the workflow. Missing evidence stays explicit.</text></g></svg>`;
for (const [name,svg] of [['hero',hero],['architecture',architecture]]) {
  await fs.writeFile(path.join(out,name+'.svg'),svg);
  await sharp(Buffer.from(svg)).png().toFile(path.join(out,name+'.png'));
}
await sharp(Buffer.from(hero)).resize(1280,640,{fit:'contain',background:'#1B2923'}).png().toFile(path.join(out,'social-preview.png'));
console.log('Rendered hero, architecture and social preview.');
