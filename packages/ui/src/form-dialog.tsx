"use client";
import type { ReactNode } from "react";
import { Button } from "./button";
import { Dialog } from "./dialog";
import { Notice } from "./feedback";
import { formValues, type FormValues } from "./use-save";

export function FormDialog({
  title,
  submit,
  tone,
  saving,
  onSubmit,
  onClose,
  children,
}: {
  title: string;
  /** Leave out when the person may look but not change anything. */
  submit?: string;
  tone?: "danger";
  saving: { isPending: boolean; error: Error | null };
  onSubmit: (values: FormValues, form: FormData) => void;
  onClose: () => void;
  children: ReactNode;
}) {
  return (
    <Dialog title={title} onClose={onClose}>
      <form
        className="space-y-5"
        onSubmit={(event) => {
          event.preventDefault();
          const form = new FormData(event.currentTarget);
          onSubmit(formValues(form), form);
        }}
      >
        {saving.error && <Notice tone="error">{saving.error.message}</Notice>}
        <fieldset disabled={!submit} className="min-w-0 space-y-5">
          <legend className="sr-only">{title}</legend>
          {children}
        </fieldset>
        <div className="flex flex-wrap justify-end gap-3">
          <Button variant="secondary" onClick={onClose}>{submit ? "Cancel" : "Close"}</Button>
          {submit && <Button type="submit" variant={tone} busy={saving.isPending}>{submit}</Button>}
        </div>
      </form>
    </Dialog>
  );
}
