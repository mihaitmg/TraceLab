/** Option model of `Dropdown`: options and their grouping under headings. */

export interface DropdownOption<T extends string> {
  value: T;
  label: string;
  /** Options sharing a group are listed under its heading, in order of first use. */
  group?: string;
  /** Secondary line under the label. */
  hint?: string;
}

export interface OptionGroup<T extends string> {
  name: string | null;
  options: { option: DropdownOption<T>; index: number }[];
}

export function groupOptions<T extends string>(options: readonly DropdownOption<T>[]): OptionGroup<T>[] {
  const groups: OptionGroup<T>[] = [];
  options.forEach((option, index) => {
    const name = option.group ?? null;
    let group = groups.find((g) => g.name === name);
    if (!group) {
      group = { name, options: [] };
      groups.push(group);
    }
    group.options.push({ option, index });
  });
  return groups;
}
