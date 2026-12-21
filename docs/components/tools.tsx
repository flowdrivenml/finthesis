"use client";
import { useSearchContext } from "fumadocs-ui/contexts/search";
import { useTheme } from "fumadocs-ui/provider/base";
export default function Tools() {
  const { setOpenSearch } = useSearchContext();
  const { resolvedTheme, setTheme } = useTheme();
  return (
    <div className="tools">
      <button
        aria-label="Search documentation"
        onClick={() => setOpenSearch(true)}
      >
        <svg viewBox="0 0 24 24">
          <circle cx="10" cy="10" r="7" />
          <path d="m15 15 6 6" />
        </svg>
      </button>
      <button
        aria-label="Switch theme"
        onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}
      >
        <svg viewBox="0 0 24 24">
          <circle cx="12" cy="12" r="9" />
          <path fill="currentColor" d="M12 3a9 9 0 0 1 0 18Z" />
        </svg>
      </button>
    </div>
  );
}
