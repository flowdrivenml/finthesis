/** More exchanges through CCXT. Nothing is chosen or fetched until the reader does. */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { X } from "lucide-react";
import { api, post } from "./api";
import type { Ccxt } from "./instruments";

type Props = {
  navigate: (path: string) => void;
  running: boolean;
  add: (exchanges: string[]) => void;
  close: () => void;
};

export default function AddExchanges({ navigate, running, add, close }: Props) {
  const client = useQueryClient();
  const [search, setSearch] = useState("");
  const [ticked, setTicked] = useState<string[]>([]);
  const found = useQuery({
    queryKey: ["instrument-ccxt"],
    queryFn: ({ signal }) => api<Ccxt>("/instruments/ccxt", signal),
  });
  const reload = () =>
    client.invalidateQueries({
      predicate: ({ queryKey }) =>
        String(queryKey[0]).startsWith("instrument") &&
        queryKey[0] !== "instrument-refresh",
    });
  const remove = useMutation({
    mutationFn: (exchange: string) =>
      post<Ccxt>("/instruments/ccxt/remove", { exchange }),
    onSuccess: reload,
  });
  const environment = useMutation({
    mutationFn: (id: string) =>
      post("/data-sources/ccxt/environment", { environment: id }),
    onSuccess: reload,
  });
  const data = found.data;
  const words = search.trim().toLowerCase();
  const matching = (data?.exchanges ?? []).filter((e) =>
    (e.name + " " + e.label).toLowerCase().includes(words),
  );
  const own = data?.environments ?? [];
  const installed = own.filter((e) => e.version);
  const list = (title: string, popular: boolean) => {
    const rows = matching.filter((e) => e.popular === popular);
    return (
      rows.length > 0 && (
        <section aria-label={title}>
          <h3>{title}</h3>
          <ul className="in-add">
            {rows.map((e) => (
              <li key={e.name}>
                {e.added ? (
                  <>
                    <span>{e.label}</span>
                    <span className="muted">Added</span>
                    <button
                      aria-label={"Remove " + e.label}
                      disabled={running || remove.isPending}
                      onClick={() => remove.mutate(e.name)}
                    >
                      Remove
                    </button>
                  </>
                ) : (
                  <label>
                    <input
                      type="checkbox"
                      checked={ticked.includes(e.name)}
                      disabled={!data?.version}
                      onChange={() =>
                        setTicked(
                          ticked.includes(e.name)
                            ? ticked.filter((x) => x !== e.name)
                            : [...ticked, e.name],
                        )
                      }
                    />
                    {e.label}
                  </label>
                )}
              </li>
            ))}
          </ul>
        </section>
      )
    );
  };
  return (
    <section className="panel pad stack" aria-label="Add exchanges">
      <div className="between">
        <h2>Add exchanges</h2>
        <button className="icon" aria-label="Close" onClick={close}>
          <X />
        </button>
      </div>
      {(found.error ?? remove.error ?? environment.error) && (
        <p role="alert">
          {(found.error ?? remove.error ?? environment.error)!.message}
        </p>
      )}
      {!data ? (
        !found.error && <p role="status">Looking for CCXT…</p>
      ) : (
        <>
          {data.version ? (
            <p className="muted">
              Through CCXT {data.version}, with thanks to{" "}
              <a
                href="https://github.com/ccxt/ccxt"
                target="_blank"
                rel="noreferrer"
              >
                the CCXT team
              </a>
              . Free, and no account or key is used.{" "}
              {installed.length > 1 && (
                <label>
                  Environment{" "}
                  <select
                    value={data.environment ?? ""}
                    onChange={(e) => environment.mutate(e.target.value)}
                  >
                    {installed.map((e) => (
                      <option key={e.id} value={e.id}>
                        {e.name} (CCXT {e.version})
                      </option>
                    ))}
                  </select>
                </label>
              )}
            </p>
          ) : (
            <>
              <strong>CCXT is not installed yet</strong>
              <p>
                It is optional and goes into an environment of your own, never
                FinThesis's. Studio installs the official package after you
                review and confirm the change.
              </p>
              <button
                className="primary"
                onClick={() =>
                  navigate(
                    own.length
                      ? `/environments?environment=${own[0].id}&add=ccxt`
                      : "/environments",
                  )
                }
              >
                {own.length ? "Install CCXT" : "Create an environment"}
              </button>
            </>
          )}
          {data.exchanges.length > 0 && (
            <>
              <input
                type="search"
                aria-label="Search exchanges"
                placeholder="Search exchanges"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
              <div className="in-add-lists">
                {list("Popular", true)}
                {list("All others", false)}
              </div>
              {!matching.length && (
                <p className="muted">No exchange matches.</p>
              )}
            </>
          )}
          {data.version && (
            <button
              className="primary in-add-button"
              disabled={!ticked.length || running}
              onClick={() => add(ticked)}
            >
              {ticked.length > 1
                ? `Add ${ticked.length} exchanges`
                : ticked.length
                  ? "Add 1 exchange"
                  : "Add"}
            </button>
          )}
        </>
      )}
    </section>
  );
}
