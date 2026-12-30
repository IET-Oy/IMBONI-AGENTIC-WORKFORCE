"use client";
import { useEffect, useLayoutEffect, useRef } from "react";

/**
 * The browser only looks after the scrolling of a whole page. Ours scrolls inside the sheet, so this does the same there:
 * a new page starts at its top, Back returns to the place someone left, and the keyboard scrolls without a click first.
 */
export function usePageScroll(pathname: string) {
  const content = useRef<HTMLElement>(null);
  const places = useRef(new Map<string, number>());
  const back = useRef(false);
  const seen = useRef(false);
  useEffect(() => {
    // The router shows the other page before anyone else hears "popstate", so this listens to what comes earlier.
    // Browsers without it start at the top. Back can also only undo a filter on this page.
    const navigation = (window as { navigation?: EventTarget }).navigation;
    const leave = (heard: Event) => {
      const event = heard as Event & { navigationType: string; destination: { url: string } };
      // The router adds a "replace" of its own after each step.
      if (event.navigationType === "replace") return;
      back.current = event.navigationType === "traverse" && new URL(event.destination.url).pathname !== window.location.pathname;
    };
    navigation?.addEventListener("navigate", leave);
    return () => navigation?.removeEventListener("navigate", leave);
  }, []);
  // Before the next picture is drawn, so the page that leaves can't note the place of the one that comes.
  useLayoutEffect(() => {
    const element = content.current;
    if (!element) return;
    const kept = places.current;
    const wanted = back.current ? (kept.get(pathname) ?? 0) : 0;
    back.current = false;
    if (!window.location.hash) element.scrollTo(0, wanted);
    // The clicked link would keep the keyboard in the navigation, although the page has changed.
    const holder = document.activeElement;
    if (holder === document.body || (seen.current && !element.contains(holder) && !holder?.closest("dialog"))) element.focus({ preventScroll: true });
    seen.current = true;

    // Going back, the page may still be loading and too short. Try again as it grows, unless someone scrolls first.
    const grown = new ResizeObserver(() => {
      element.scrollTo(0, wanted);
      if (element.scrollTop >= wanted - 1) grown.disconnect();
    });
    const stop = () => grown.disconnect();
    if (wanted && element.firstElementChild) grown.observe(element.firstElementChild);
    const late = setTimeout(stop, 3000);
    const keep = () => kept.set(pathname, element.scrollTop);
    const hands = ["wheel", "touchstart", "keydown", "pointerdown"] as const;
    hands.forEach((name) => element.addEventListener(name, stop, { passive: true }));
    element.addEventListener("scroll", keep, { passive: true });
    return () => {
      stop();
      clearTimeout(late);
      hands.forEach((name) => element.removeEventListener(name, stop));
      element.removeEventListener("scroll", keep);
    };
  }, [pathname]);
  return content;
}
