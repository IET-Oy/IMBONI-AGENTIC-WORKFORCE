export function Segmented<T extends string>({ label, value, options, onChange }: {
  label: string;
  value: T;
  options: readonly (readonly [T, string])[];
  onChange: (value: T) => void;
}) {
  return (
    <div role="group" aria-label={label} className="bg-sunken mb-4 inline-flex max-w-full flex-wrap rounded-lg p-1">
      {options.map(([key, text]) => (
        <button
          key={key} type="button" aria-pressed={value === key} onClick={() => onChange(key)}
          className="text-muted aria-pressed:bg-surface aria-pressed:text-ink min-h-11 rounded-md px-3 text-sm font-semibold aria-pressed:shadow-sm sm:px-4"
        >
          {text}
        </button>
      ))}
    </div>
  );
}
