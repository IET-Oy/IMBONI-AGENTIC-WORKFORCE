import type { Register } from "./api/client";

export type RecordField = Register["fields"][number];
export const KINDS: Record<RecordField["kind"], string> = { text: "Text", number: "Number", date: "Date", choice: "A choice" };

/** A field as it is being edited. Its key is made from the first name and then never changes, so saved values stay. */
export type FieldDraft = { id: string; key: string; name: string; kind: RecordField["kind"]; required: boolean; options: string };

export const toDrafts = (fields: RecordField[]): FieldDraft[] =>
  fields.map((field) => ({ id: field.key, key: field.key, name: field.name, kind: field.kind ?? "text", required: field.required ?? false, options: (field.options ?? []).join("\n") }));

export function toFields(drafts: FieldDraft[]): RecordField[] {
  const taken = new Set(drafts.map((draft) => draft.key).filter(Boolean));
  return drafts.map(({ key, name, kind, required, options }) => ({
    key: key || newKey(name, taken), name: name.trim(), kind, required,
    options: kind === "choice" ? options.split("\n").map((option) => option.trim()).filter(Boolean) : [],
  }));
}

function newKey(name: string, taken: Set<string>): string {
  const plain = name.normalize("NFKD").replaceAll(/\p{M}/gu, "").toLowerCase().replaceAll(/[^a-z0-9]+/g, "_").replace(/^[^a-z]+/, "").slice(0, 30).replace(/_+$/, "") || "field";
  let key = plain;
  for (let number = 2; taken.has(key); number++) key = `${plain}_${number}`;
  taken.add(key);
  return key;
}
