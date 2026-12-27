/** The Data sources entry: a list that stays open or closed as it was left. */
import { useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { libraries, sources } from "./sources";
import type { Tool } from "./tools";

const KEY = "studio:data-sources-open";

export default function DataSourcesMenu({
  item: { name, icon: Icon, path },
  navigate,
}: {
  item: Tool;
  navigate: (path: string) => void;
}) {
  const [open, setOpen] = useState(() => localStorage.getItem(KEY) !== "false");
  const link = (id: string, label: string, tag: string) => (
    <a
      key={id}
      href={path + "/" + id}
      aria-current={location.pathname === path + "/" + id ? "page" : undefined}
      onClick={(e) => {
        if (e.metaKey || e.ctrlKey) return;
        e.preventDefault();
        navigate(path + "/" + id);
      }}
    >
      <span>{label}</span>
      <small>{tag}</small>
    </a>
  );
  return (
    <>
      <button
        type="button"
        className="sb-sources"
        aria-label={name}
        aria-expanded={open}
        title={name}
        onClick={(e) => {
          // The icon-only sidebar has no room for the list.
          const label = e.currentTarget.querySelector("span");
          if (label && !label.checkVisibility()) return navigate(path);
          setOpen(!open);
          localStorage.setItem(KEY, String(!open));
        }}
      >
        <Icon />
        <span>{name}</span>
        {open ? (
          <ChevronDown className="sb-chevron" />
        ) : (
          <ChevronRight className="sb-chevron" />
        )}
      </button>
      {open && (
        <div className="sb-list" role="group" aria-label="Sources">
          {link("mine", "My data", "")}
          {sources.map((s) => link(s.id, s.name, s.tag))}
          <hr />
          {libraries.map((l) => link(l.id, l.name, l.tag))}
        </div>
      )}
    </>
  );
}
