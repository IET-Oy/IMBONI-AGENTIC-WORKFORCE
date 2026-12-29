import { useId, type ComponentProps, type ReactNode } from "react";
import type { Option } from "@/lib/regions";

const CONTROL =
  "min-h-11 w-full rounded-lg border border-control bg-surface px-3 text-base text-ink placeholder:text-muted disabled:bg-sunken disabled:text-muted md:text-sm";

function Wrap({ id, label, hint, children }: { id: string; label: string; hint?: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <label htmlFor={id} className="mb-1.5 block text-sm font-medium">
        {label}
      </label>
      {children}
      {hint && (
        <p id={`${id}-hint`} className="text-muted mt-1.5 text-sm">
          {hint}
        </p>
      )}
    </div>
  );
}

export function TextField({ label, hint, ...props }: ComponentProps<"input"> & { label: string; hint?: string }) {
  const id = useId();
  return (
    <Wrap id={id} label={label} hint={hint}>
      <input id={id} aria-describedby={hint ? `${id}-hint` : undefined} {...props} className={CONTROL} />
    </Wrap>
  );
}

export function SelectField({
  label,
  hint,
  options,
  placeholder,
  ...props
}: ComponentProps<"select"> & { label: string; hint?: string; options: Option[]; placeholder?: string }) {
  const id = useId();
  return (
    <Wrap id={id} label={label} hint={hint}>
      <select id={id} aria-describedby={hint ? `${id}-hint` : undefined} {...props} className={CONTROL}>
        {placeholder !== undefined && <option value="">{placeholder}</option>}
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </Wrap>
  );
}
