import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";

export function SortHeader({ field, label, sort, onSort, className = "" }: {
  field: string;
  label: string;
  sort: string;
  onSort: (sort: string) => void;
  className?: string;
}) {
  const direction = sort === field ? "ascending" : sort === `-${field}` ? "descending" : "none";
  const Icon = { ascending: ArrowUp, descending: ArrowDown, none: ArrowUpDown }[direction];
  return (
    <th scope="col" aria-sort={direction} className={`px-1 ${className}`}>
      <button
        type="button" onClick={() => onSort(direction === "ascending" ? `-${field}` : field)}
        className="hover:bg-sunken flex min-h-11 items-center gap-1.5 rounded-lg px-3 font-semibold"
      >
        {label} <Icon aria-hidden className="size-3.5" />
      </button>
    </th>
  );
}
