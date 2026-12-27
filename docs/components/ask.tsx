"use client";
import { useSearchContext } from "fumadocs-ui/contexts/search";

/** Looks like a field; opens the documentation search. */
export default function Ask() {
  const { setOpenSearch } = useSearchContext();
  return (
    <button
      type="button"
      className="need-ask"
      onClick={() => setOpenSearch(true)}
    >
      Try: import a CSV
    </button>
  );
}
