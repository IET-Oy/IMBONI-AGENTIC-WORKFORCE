"use client";
import { Search } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import type { NavGroup } from "./app-shell";
import { Dialog } from "./dialog";
import { TextField } from "./field";

/** Jumps to any page by typing a part of its name. Ctrl or Command with K opens it. */
export function FindPage({ groups }: { groups: NavGroup[] }) {
  const router = useRouter();
  const [shown, setShown] = useState(false);
  const [words, setWords] = useState("");
  const pages = groups.flatMap((group) => group.items).filter(({ label }) => label.toLowerCase().includes(words.trim().toLowerCase()));
  const open = () => { setWords(""); setShown(true); };
  useEffect(() => {
    const press = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() !== "k" || !(event.ctrlKey || event.metaKey) || document.querySelector("dialog[open]")) return;
      event.preventDefault();
      open();
    };
    window.addEventListener("keydown", press);
    return () => window.removeEventListener("keydown", press);
  }, []);
  return (
    <>
      <button type="button" aria-haspopup="dialog" onClick={open} className="glass-control border-control text-muted flex border min-h-11 min-w-11 items-center justify-center gap-2 rounded-full px-3 text-sm font-medium whitespace-nowrap lg:w-full lg:max-w-md lg:px-4 lg:justify-start">
        <Search aria-hidden className="size-4" /> <span className="max-lg:sr-only">Find a page</span>
      </button>
      {shown && (
        <Dialog title="Find a page" onClose={() => setShown(false)}>
          <form onSubmit={(event) => { event.preventDefault(); if (pages[0]) { setShown(false); router.push(pages[0].href); } }}>
            <TextField label="Name of the page" type="search" autoFocus autoComplete="off" value={words} onChange={(event) => setWords(event.target.value)} />
          </form>
          <ul className="mt-3">
            {pages.map(({ href, label, icon: Icon }) => (
              <li key={href}>
                <Link href={href} onClick={() => setShown(false)} className="hover:bg-sunken flex min-h-11 items-center gap-3 rounded-lg px-3 text-sm font-medium"><Icon aria-hidden className="text-muted size-5" /> {label}</Link>
              </li>
            ))}
          </ul>
          {pages.length === 0 && <p role="status" className="text-muted py-4 text-sm">No page has that name.</p>}
        </Dialog>
      )}
    </>
  );
}
