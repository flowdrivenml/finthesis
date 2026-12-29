/** Get data, and under it the sources: a list that stays as it was left. */
import { useState } from "react";
import { ChevronDown, ChevronRight, KeyRound } from "lucide-react";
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
      href={"/data-sources/" + id}
      aria-current={
        location.pathname === "/data-sources/" + id ? "page" : undefined
      }
      onClick={(e) => {
        if (e.metaKey || e.ctrlKey) return;
        e.preventDefault();
        navigate("/data-sources/" + id);
      }}
    >
      <span>{label}</span>
      <small>{tag}</small>
    </a>
  );
  return (
    <>
      <a
        href={path}
        title={name}
        aria-current={location.pathname === path ? "page" : undefined}
        onClick={(e) => {
          if (e.metaKey || e.ctrlKey) return;
          e.preventDefault();
          navigate(path);
        }}
      >
        <Icon />
        <span>{name}</span>
      </a>
      <button
        type="button"
        className="sb-sources"
        aria-expanded={open}
        title="Sources and keys"
        onClick={(e) => {
          // The icon-only sidebar has no room for the list.
          const label = e.currentTarget.querySelector("span");
          if (label && !label.checkVisibility())
            return navigate("/data-sources/" + sources[0].id);
          setOpen(!open);
          localStorage.setItem(KEY, String(!open));
        }}
      >
        <KeyRound />
        <span>Sources and keys</span>
        {open ? (
          <ChevronDown className="sb-chevron" />
        ) : (
          <ChevronRight className="sb-chevron" />
        )}
      </button>
      {open && (
        <div className="sb-list" role="group" aria-label="Sources">
          <a
            href="/connect"
            aria-current={location.pathname === "/connect" ? "page" : undefined}
            onClick={(e) => {
              if (e.metaKey || e.ctrlKey) return;
              e.preventDefault();
              navigate("/connect");
            }}
          >
            <span>Connect</span>
            <small>Keys</small>
          </a>
          <hr />
          {sources.map((s) => link(s.id, s.name, s.tag))}
          <hr />
          {libraries.map((l) => link(l.id, l.name, l.tag))}
          {link("alpaca", "Alpaca", "Free key")}
        </div>
      )}
    </>
  );
}
