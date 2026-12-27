import { useEffect, useRef } from "react";

/** Close an open <details> menu on Escape or a click elsewhere. */
export function useDismiss() {
  const menu = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    function away(e: Event) {
      const element = menu.current;
      if (!element?.open) return;
      if (e instanceof KeyboardEvent) {
        if (e.key !== "Escape") return;
        element.querySelector("summary")?.focus();
      } else if (element.contains(e.target as Node)) return;
      element.open = false;
    }
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", away);
    return () => {
      document.removeEventListener("pointerdown", away);
      document.removeEventListener("keydown", away);
    };
  }, []);
  return menu;
}
