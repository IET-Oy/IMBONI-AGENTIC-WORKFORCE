"use client";
import { useState } from "react";
import { SelectField, TextField } from "@/components/ui/field";
import { regionOptions } from "@/lib/regions";

type Values = { name?: string; country?: string; currency?: string; timezone?: string };

/** Uses region names from the browser, so it must not be rendered on the server. */
export default function WorkspaceFields({ values = {} }: { values?: Values }) {
  const [options] = useState(regionOptions);
  const timezone = values.timezone ?? Intl.DateTimeFormat().resolvedOptions().timeZone;
  const timezones = options.timezones.some((o) => o.value === timezone)
    ? options.timezones
    : [{ value: timezone, label: timezone }, ...options.timezones];
  return (
    <>
      <TextField
        label="Company name" name="name" autoComplete="organization"
        minLength={2} maxLength={120} defaultValue={values.name} required
      />
      <SelectField label="Country" name="country" options={options.countries} placeholder="Choose a country" defaultValue={values.country} required />
      <SelectField label="Currency" name="currency" options={options.currencies} placeholder="Choose a currency" defaultValue={values.currency} required />
      <SelectField label="Timezone" name="timezone" options={timezones} defaultValue={timezone} hint="Used for schedules and for the dates you see" required />
    </>
  );
}
