export function Segmented<T extends string>({ label, value, options, onChange }: {
  label: string;
  value: T;
  options: readonly (readonly [T, string])[];
  onChange: (value: T) => void;
}) {
  return (
    <div role="group" aria-label={label} className="glass-loose mb-4 bg-(--well) inline-flex max-w-full flex-wrap rounded-3xl p-1">
      {options.map(([key, text]) => (
        <button
          key={key} type="button" aria-pressed={value === key} onClick={() => onChange(key)}
          className="text-muted aria-pressed:bg-accent aria-pressed:text-white aria-pressed:shadow-(--control-shadow) min-h-11 rounded-full px-3 text-sm font-semibold sm:px-4"
        >
          {text}
        </button>
      ))}
    </div>
  );
}
