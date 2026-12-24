import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { api } from "./api";
import { AppIcon } from "./AppIcon";
import type { FlathubApp } from "./apps";
import type { Wanted } from "./InstallDialog";

/** A separate search. Nothing is sent until the user asks. */
export function FlathubSearch({
  install,
}: {
  install: (wanted: Wanted) => void;
}) {
  const [shown, show] = useState(false);
  const [query, setQuery] = useState("");
  const search = useMutation({
    mutationFn: (text: string) =>
      api<FlathubApp[]>("/apps/flathub?q=" + encodeURIComponent(text)),
  });
  if (!shown)
    return (
      <p className="row">
        <span className="muted">Need something else?</span>
        <button onClick={() => show(true)}>
          <Search />
          Search Flathub
        </button>
      </p>
    );
  return (
    <section className="stack" aria-labelledby="flathub">
      <h2 id="flathub">Search Flathub</h2>
      <p className="muted">
        Developer and science apps with a stated license. Your search text is
        sent to flathub.org.
      </p>
      <form
        className="row"
        onSubmit={(e) => {
          e.preventDefault();
          if (query.trim()) search.mutate(query.trim());
        }}
      >
        <input
          autoFocus
          aria-label="Flathub query"
          placeholder="For example: database"
          value={query}
          maxLength={80}
          onChange={(e) => setQuery(e.target.value)}
        />
        <button disabled={search.isPending || !query.trim()}>Search</button>
      </form>
      {search.isPending && <p role="status">Searching Flathub…</p>}
      {search.error && <p role="alert">{search.error.message}</p>}
      {search.data && !search.data.length && (
        <p className="muted">Flathub has no matching developer app.</p>
      )}
      <ul className="app-rows" aria-label="Flathub results">
        {search.data?.map((app) => (
          <li key={app.id}>
            <AppIcon id={"flathub:" + app.id} />
            <div>
              <strong>{app.name}</strong>
              <p className="muted">{app.sentence}</p>
              <small className={app.open_source ? "open" : "account"}>
                {app.open_source ? "Open source" : "Not open source"} ·{" "}
                {app.license}
              </small>
              <small className="muted">
                {app.developer}
                {app.verified ? " · Verified" : ""}
              </small>
            </div>
            {app.installed ? (
              <span className="muted">Installed</span>
            ) : (
              <button
                className="primary"
                aria-label={"Install " + app.name}
                onClick={() =>
                  install({
                    id: "flathub:" + app.id,
                    name: app.name,
                    website: "https://flathub.org/apps/" + app.id,
                  })
                }
              >
                Install
              </button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
