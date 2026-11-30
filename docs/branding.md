# SourcePilot — Graphite / Supply links

Selected identity: two interlocking rounded links, porcelain and citrus, on graphite. The wordmark pairs a heavier Source with a quieter Pilot. The mark is decorative beside the readable name.

| Role | Colour |
|---|---|
| Primary | `#263D35` |
| Ink / dark feature panels | `#1B2923` |
| Canvas | `#F7F8F3` |
| Citrus accent | `#C8E66B` |
| Working surface | `#FFFFFF` |
| Muted text | `#5F7063` |
| Divider | `#DCE3D7` |

Citrus highlights the opening action, headline and second link. Use dark ink on citrus. Working actions use white on graphite. Amber remains a verification/budget warning; red remains rejection/error. Success remains green rather than acquiring a decorative citrus meaning.

Use `src/components/BrandLogo.tsx` for app branding. The canonical vector is `apps/web/public/brand/supply-links.svg`; do not redraw it independently in page components. Existing neutral and teal Tailwind utility names resolve to the selected stone/graphite palette through `globals.css`, preserving the shared component/state structure.

Derived assets: multi-size `favicon.ico` (16/32/48/64), `icon.svg`, 180px Apple icon and a 256px PNG mark. Regenerate from `apps/web` with:

```powershell
node scripts/generate-brand-assets.mjs
```

The generator uses Sharp already installed with Next.js. No new production dependency was added.

Public repository illustrations and screenshots are in `assets/readme`. The design uses the selected Graphite / Supply links identity. Private account records and internal QA captures are excluded from publication.
