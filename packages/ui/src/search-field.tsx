"use client";
import { useEffect, useRef } from "react";
import { TextField } from "./field";

/** Waits for a pause in typing before searching. */
export function SearchField({ label, value, onSearch }: { label: string; value: string; onSearch: (value: string) => void }) {
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  return (
    <TextField
      type="search"
      label={label}
      defaultValue={value}
      maxLength={100}
      onChange={(event) => {
        const next = event.target.value.trim();
        clearTimeout(timer.current);
        timer.current = setTimeout(() => onSearch(next), 300);
      }}
    />
  );
}
