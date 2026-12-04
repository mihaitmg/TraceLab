import { BookOpen } from "lucide-react";
import { PRESETS, type PresetCategory } from "../../presets";

const CATEGORIES: readonly PresetCategory[] = ["Trees & graphs", "Arrays & matrices", "Lists & memory"];

export function PresetPicker({ value, onSelect, disabled }: { value: string | null; onSelect: (id: string) => void; disabled?: boolean }) {
  const current = PRESETS.find((p) => p.id === value);
  return (
    <label className="flex h-8 min-w-0 items-center gap-2 rounded-md border border-slate-700/80 bg-slate-900 px-2 text-xs text-slate-400" title={current?.summary ?? "Load a curated example program"}>
      <BookOpen className="size-3.5 shrink-0 text-sky-400" />
      <select
        className="min-w-0 cursor-pointer bg-transparent text-slate-200 outline-none disabled:cursor-not-allowed"
        aria-label="Example program"
        value={value ?? ""}
        disabled={disabled}
        onChange={(e) => { if (e.target.value) onSelect(e.target.value); }}
      >
        <option value="" disabled>{value ? "Examples" : "Custom program"}</option>
        {CATEGORIES.map((category) => (
          <optgroup key={category} label={category}>
            {PRESETS.filter((p) => p.category === category).map((p) => (
              <option key={p.id} value={p.id}>{p.title}</option>
            ))}
          </optgroup>
        ))}
      </select>
    </label>
  );
}
