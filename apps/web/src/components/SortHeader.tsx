"use client";
import { useState, type ReactNode } from "react";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";

export type SortDir = "asc" | "desc";

/** Column sort state; clicking the active column flips direction. */
export function useSort<K extends string>(initialKey: K, initialDir: SortDir = "asc") {
  const [key, setKey] = useState<K>(initialKey);
  const [dir, setDir] = useState<SortDir>(initialDir);
  function toggle(next: K, defaultDir: SortDir = "asc") {
    if (next === key) setDir(d => (d === "asc" ? "desc" : "asc"));
    else { setKey(next); setDir(defaultDir); }
  }
  return { key, dir, toggle, set: (k: K, d: SortDir) => { setKey(k); setDir(d); } };
}

/** Compares two values; null/undefined always sort last regardless of direction. */
export function compareValues(a: unknown, b: unknown, dir: SortDir): number {
  const aMissing = a === null || a === undefined || a === "";
  const bMissing = b === null || b === undefined || b === "";
  if (aMissing || bMissing) return aMissing === bMissing ? 0 : aMissing ? 1 : -1;
  const result = typeof a === "number" && typeof b === "number" ? a - b : String(a).localeCompare(String(b), "en-IN", { numeric: true });
  return dir === "asc" ? result : -result;
}

export function SortHeader<K extends string>({ label, sortKey, state, align = "left", defaultDir = "asc", className = "" }: {
  label: ReactNode; sortKey: K; state: { key: K; dir: SortDir; toggle: (k: K, d?: SortDir) => void };
  align?: "left" | "right"; defaultDir?: SortDir; className?: string;
}) {
  const active = state.key === sortKey;
  const Icon = !active ? ArrowUpDown : state.dir === "asc" ? ArrowUp : ArrowDown;
  return <th aria-sort={active ? (state.dir === "asc" ? "ascending" : "descending") : "none"} className={`${align === "right" ? "num" : ""} ${className}`}>
    <button type="button" className={`sp-sort ${align === "right" ? "flex-row-reverse" : ""} ${active ? "is-active" : ""}`} onClick={() => state.toggle(sortKey, defaultDir)}>
      {label}<Icon className="h-3 w-3 shrink-0" aria-hidden="true" />
    </button>
  </th>;
}
