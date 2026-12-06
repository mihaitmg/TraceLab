/** Header picker for the curated example programs, grouped by category. */
import { BookOpen } from "lucide-react";
import { Dropdown } from "../../components/Dropdown";
import type { DropdownOption } from "../../components/dropdownOptions";
import { PRESETS, type PresetCategory } from "../../presets";

const CATEGORIES: readonly PresetCategory[] = ["Showcase", "Trees & graphs", "Arrays & matrices", "Lists & memory"];

const OPTIONS: readonly DropdownOption<string>[] = CATEGORIES.flatMap((category) =>
  PRESETS.filter((p) => p.category === category).map((p) => ({ value: p.id, label: p.title, group: category, hint: p.summary })),
);

export function PresetPicker({ value, onSelect, disabled }: { value: string | null; onSelect: (id: string) => void; disabled?: boolean }) {
  const current = PRESETS.find((p) => p.id === value);
  return (
    <Dropdown
      className="w-56 min-w-0"
      label="Example program"
      title={current?.summary ?? "Load a curated example program"}
      icon={<BookOpen className="size-3.5 shrink-0 text-sky-400" />}
      value={current ? current.id : null}
      placeholder="Custom program"
      options={OPTIONS}
      onChange={onSelect}
      disabled={disabled ?? false}
      menuClassName="w-80"
    />
  );
}
