"use client";

import type { RequirementSpec } from "@/types/procurement";
import { useRef, useState } from "react";

export function RequirementGrid({ requirements, onChange, disabled }: {
  requirements: RequirementSpec[]; onChange: (rows: RequirementSpec[]) => void; disabled: boolean;
}) {
  const [deleted, setDeleted] = useState<{ row: RequirementSpec; index: number } | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const [addingSpec, setAddingSpec] = useState<string | null>(null);
  const [specName, setSpecName] = useState("");
  const [specValue, setSpecValue] = useState("");
  function edit(index: number, patch: Partial<RequirementSpec>) {
    onChange(requirements.map((row, i) => i === index ? { ...row, ...patch, approved_alternative_ids: [] } : row));
  }
  return <section className="space-y-3">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div><h2 className="text-lg font-bold">Requirement grid</h2><p className="text-sm text-slate-600">Estimated research: <strong>{requirements.length * 18} credits</strong> · 18 per item, actual usage varies with discovery and retries.</p></div>
      <button className="sp-button" disabled={disabled} onClick={() => onChange([...requirements, {
        id: crypto.randomUUID(), item_name: "", quantity: 1, unit: "pcs", category: "electronics",
        hard_specs: {}, soft_prefs: {}, unknown_fields: [], allow_equivalents: true, approved_alternative_ids: [],
      }])}>+ Add requirement</button>
    </div>
    {deleted && <p role="status" className="text-sm text-amber-900">Removed {deleted.row.item_name || "requirement"}. <button type="button" disabled={disabled} className="min-h-11 px-2 font-semibold underline" onClick={() => { const next = [...requirements]; if (!next.some(row => row.id === deleted.row.id)) next.splice(Math.min(deleted.index, next.length), 0, deleted.row); onChange(next); setDeleted(null); }}>Undo deletion</button></p>}
    <div className="sp-table-wrap" role="region" aria-label="Editable requirements" tabIndex={0}>
      <table className="sp-table max-lg:block" role="table"><thead className="hidden lg:table-header-group"><tr><th>Item &amp; MPN</th><th>Quantity</th><th>Hard specifications</th><th>Equivalents</th><th>Row</th></tr></thead>
        <tbody className="block lg:table-row-group">{requirements.map((req, index) => <tr key={req.id} className="block border-b-4 border-slate-100 lg:table-row lg:border-b-0" role="row">
          <td className="block lg:table-cell lg:min-w-56" role="cell"><label className="block text-xs font-semibold lg:sr-only" htmlFor={`item-${req.id}`}>Item name, row {index + 1}</label><input id={`item-${req.id}`} className="sp-input" value={req.item_name} disabled={disabled} onChange={e => edit(index, { item_name: e.target.value })} required />
            <label className="mt-2 block text-xs text-slate-500" htmlFor={`mpn-${req.id}`}>MPN</label><input id={`mpn-${req.id}`} className="sp-input font-mono" value={req.mpn ?? ""} disabled={disabled} onChange={e => edit(index, { mpn: e.target.value || null })} /></td>
          <td className="block lg:table-cell" role="cell"><label className="block text-xs font-semibold lg:sr-only" htmlFor={`qty-${req.id}`}>Quantity, row {index + 1}</label><input id={`qty-${req.id}`} className="sp-input w-24" type="number" min={1} step={1} value={req.quantity || ""} disabled={disabled} onChange={e => edit(index, { quantity: Number(e.target.value) })} /></td>
          <td className="block lg:table-cell lg:min-w-64" role="cell"><div className="grid grid-cols-3 gap-2">{([
            ["pin_count", "Pins"], ["voltage_v", "Voltage (V)"], ["power_w", "Power (W)"],
          ] as const).map(([key, label]) => <div key={key}><label className="block text-xs text-slate-600" htmlFor={`${key}-${req.id}`}>{label}</label><input id={`${key}-${req.id}`} className="sp-input" type="number" min={0} step={key === "pin_count" ? 1 : "any"} value={String(req.hard_specs[key] ?? "")} disabled={disabled} onChange={e => {
            const hard_specs = { ...req.hard_specs };
            if (e.target.value === "") delete hard_specs[key]; else hard_specs[key] = Number(e.target.value);
            edit(index, { hard_specs, approved_alternative_ids: [] });
          }} /></div>)}</div>
            <details className="mt-3"><summary className="cursor-pointer text-xs font-semibold text-slate-600">Additional hard specifications</summary>
              {Object.entries(req.hard_specs).filter(([key]) => !["pin_count", "voltage_v", "power_w"].includes(key)).map(([key, value]) => <div key={key} className="mt-2"><label className="block text-xs text-slate-600" htmlFor={"extra-" + req.id + "-" + key}>{key.replaceAll("_", " ")}</label>{typeof value === "boolean" ? <input id={"extra-" + req.id + "-" + key} type="checkbox" checked={value} disabled={disabled} onChange={event => edit(index, { hard_specs: { ...req.hard_specs, [key]: event.target.checked }, approved_alternative_ids: [] })} /> : <input id={"extra-" + req.id + "-" + key} className="sp-input" value={typeof value === "object" ? JSON.stringify(value) : String(value ?? "")} readOnly={typeof value === "object"} disabled={disabled} type={typeof value === "number" ? "number" : "text"} step="any" onChange={event => edit(index, { hard_specs: { ...req.hard_specs, [key]: typeof value === "number" ? Number(event.target.value) : event.target.value }, approved_alternative_ids: [] })} />}</div>)}
              <button type="button" className="sp-button mt-3" disabled={disabled} onClick={() => { setAddingSpec(req.id ?? ""); setSpecName(""); setSpecValue(""); dialog.current?.showModal(); }}>+ Add specification</button>
            </details>
          </td>
          <td className="block lg:table-cell" role="cell"><label htmlFor={`equiv-${req.id}`} className="flex min-h-11 items-center gap-2 text-sm"><input id={`equiv-${req.id}`} type="checkbox" checked={req.allow_equivalents} disabled={disabled} onChange={e => edit(index, { allow_equivalents: e.target.checked })} />Allow equivalents</label></td>
          <td className="block lg:table-cell" role="cell"><button className="sp-button text-red-700" disabled={disabled || requirements.length <= 1} onClick={() => { setDeleted({ row: req, index }); onChange(requirements.filter((_, i) => i !== index)); }} aria-label={`Delete requirement row ${index + 1}`}>Delete</button></td>
        </tr>)}</tbody>
      </table>
    </div>
    <dialog ref={dialog} aria-labelledby="add-spec-title" className="m-auto w-[min(420px,92vw)] rounded-xl border border-slate-200 p-5" onClose={() => setAddingSpec(null)}>
      <form onSubmit={event => {
        event.preventDefault(); const index = requirements.findIndex(row => row.id === addingSpec);
        if (index < 0 || !specName.trim() || !specValue.trim() || ["__proto__", "constructor", "prototype"].includes(specName.trim())) return;
        edit(index, { hard_specs: { ...requirements[index].hard_specs, [specName.trim()]: specValue.trim() }, approved_alternative_ids: [] });
        dialog.current?.close();
      }}>
        <h3 id="add-spec-title" className="text-lg font-bold">Add a hard specification</h3>
        <label htmlFor="new-spec-name" className="mt-4 block text-sm font-semibold">Specification name</label><input id="new-spec-name" className="sp-input" required maxLength={80} value={specName} onChange={event => setSpecName(event.target.value)} placeholder="For example: memory_gb" />
        <label htmlFor="new-spec-value" className="mt-3 block text-sm font-semibold">Required value</label><input id="new-spec-value" className="sp-input" required maxLength={400} value={specValue} onChange={event => setSpecValue(event.target.value)} placeholder="For example: 8" />
        <div className="mt-4 flex gap-2"><button type="submit" className="sp-button bg-teal-700 text-white">Add specification</button><button type="button" className="sp-button" onClick={() => dialog.current?.close()}>Cancel</button></div>
      </form>
    </dialog>
    <p className="text-xs text-slate-500">Save edits before solving. Changed requirements invalidate previous plans and action drafts; source evidence is retained for review.</p>
  </section>;
}
