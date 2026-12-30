import { useId, type ComponentProps, type ReactNode } from "react";
import type { Option } from "./regions";

const CONTROL =
  "min-h-11 w-full rounded-lg glass-control border border-control px-3 text-base text-ink placeholder:text-muted disabled:text-muted md:text-sm";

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
      <input id={id} aria-describedby={hint ? `${id}-hint` : undefined} {...props} className={props.type === "file" ? `${CONTROL} py-2.5` : CONTROL} />
    </Wrap>
  );
}

export function TextArea({ label, hint, ...props }: ComponentProps<"textarea"> & { label: string; hint?: string }) {
  const id = useId();
  return (
    <Wrap id={id} label={label} hint={hint}>
      <textarea id={id} rows={4} aria-describedby={hint ? `${id}-hint` : undefined} {...props} className={`${CONTROL} py-2`} />
    </Wrap>
  );
}

export function Checkbox({ label, hint, ...props }: ComponentProps<"input"> & { label: string; hint?: string }) {
  const id = useId();
  return (
    <div className="flex min-h-11 flex-row-reverse items-start justify-between gap-4 py-2">
      <input id={id} type="checkbox" aria-describedby={hint ? `${id}-hint` : undefined} {...props} className="switch" />
      <div className="min-w-0 flex-1 pt-1 text-sm">
        <label htmlFor={id} className={props.disabled ? "text-muted" : "font-medium"}>{label}</label>
        {hint && <p id={`${id}-hint`} className="text-muted">{hint}</p>}
      </div>
    </div>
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
