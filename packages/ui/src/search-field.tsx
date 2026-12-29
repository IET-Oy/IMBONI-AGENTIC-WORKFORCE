"use client";
import { useEffect, useRef } from "react";
import { TextField } from "./field";

/** Waits for a pause in typing, or for leaving the box: a late search would undo a click on a result. */
export function SearchField({ label, value, onSearch }: { label: string; value: string; onSearch: (value: string) => void }) {
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const waiting = useRef<string>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  function search() {
    clearTimeout(timer.current);
    if (waiting.current === undefined) return;
    onSearch(waiting.current);
    waiting.current = undefined;
  }
  return (
    <TextField
      type="search"
      label={label}
      defaultValue={value}
      maxLength={100}
      onChange={(event) => {
        waiting.current = event.target.value.trim();
        clearTimeout(timer.current);
        timer.current = setTimeout(search, 300);
      }}
      onBlur={search}
    />
  );
}
