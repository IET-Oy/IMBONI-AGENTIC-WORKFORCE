"use client";
import { useMutation, useQueryClient, type QueryKey } from "@tanstack/react-query";
import { useToast } from "./toast";

/** Saves, then confirms and refreshes. The confirmation only appears after the server accepts. */
export function useSave<Input = void, Output = unknown>({
  save,
  message,
  refresh,
  onDone,
  onError,
}: {
  save: (input: Input) => Promise<Output>;
  message: string | ((output: Output, input: Input) => string);
  refresh: QueryKey;
  onDone?: (output: Output) => void;
  onError?: (error: Error) => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  return useMutation<Output, Error, Input>({
    mutationFn: save,
    onError,
    onSuccess: async (output, input) => {
      toast(typeof message === "string" ? message : message(output, input));
      onDone?.(output);
      await queryClient.invalidateQueries({ queryKey: refresh });
    },
  });
}

/** Reads text from a form. An empty choice becomes null. */
export const formValues = (form: FormData) => ({
  text: (key: string) => String(form.get(key) ?? "").trim(),
  id: (key: string) => String(form.get(key) ?? "") || null,
  number: (key: string) => Number(form.get(key)),
  checked: (key: string) => form.has(key),
});
export type FormValues = ReturnType<typeof formValues>;
