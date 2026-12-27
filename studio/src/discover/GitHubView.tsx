import { useEffect, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Search, Star, X } from "lucide-react";
import { api, post } from "../api";
import {
  ago,
  describeError,
  emptyFilters,
  precise,
  type Filters,
  type Schema,
} from "./model";
import { useDiscovery } from "./context";
import { Browse, type Scope } from "./Browse";

export function GitHubView() {
  const { overview, changed, open } = useDiscovery();
  const [text, setText] = useState("");
  const [language, setLanguage] = useState("");
  const [stars, setStars] = useState(0);
  const [name, setName] = useState("");
  const [username, setUsername] = useState("");
  const [scope, setScope] = useState<Scope & { title: string }>();
  const [filters, setFilters] = useState(emptyFilters());
  const [page, setPage] = useState(1);
  const show = (next: Scope & { title: string }) => {
    setScope(next);
    setFilters(emptyFilters());
    setPage(1);
  };
  const search = useMutation({
    mutationFn: () =>
      post<Schema["GitHubResults"]>("/discover/github/search", {
        query: text,
        language,
        min_stars: stars,
      }),
    onSuccess: async (result) => {
      await changed();
      show({
        scope: "ids",
        ids: result.ids.slice(0, 200),
        title: `GitHub reports ${precise(result.total)} matches${
          result.limited
            ? ` · showing its first ${result.ids.length}, not every match`
            : ""
        }`,
      });
    },
  });
  const lookup = useMutation({
    mutationFn: () =>
      post<{ id: number }>("/discover/github/repository", {
        full_name: name.trim(),
      }),
    onSuccess: async ({ id }) => {
      await changed();
      open(id);
    },
  });
  const stargazer = useMutation({
    mutationFn: (user: string) =>
      post<Schema["StarAccount"]>("/discover/stars", { username: user }),
    onSuccess: async (account) => {
      setUsername("");
      await changed();
      show({
        scope: "stars",
        reference: account.username,
        title: `Public stars of ${account.username}`,
      });
    },
  });
  const forget = useMutation({
    mutationFn: (user: string) =>
      post("/discover/stars/remove", { username: user }),
    onSuccess: async () => {
      setScope(undefined);
      await changed();
    },
  });
  // "My stars" in the header's GitHub menu asks for them here.
  const mine = new URLSearchParams(location.search).get("stars");
  useEffect(() => {
    if (!mine) return;
    void api<Schema["LoginStatus"]>("/discover/login").then((login) => {
      if (login.username) stargazer.mutate(login.username);
    });
  }, [mine]);
  const error = search.error ?? lookup.error ?? stargazer.error ?? forget.error;
  return (
    <div className="stack">
      <div className="dc-github">
        <section className="panel pad stack">
          <h2>Search GitHub directly</h2>
          <p className="muted">
            Sends one request when you press Search and adds the results to your
            local catalogue. Qualifiers such as <code>topic:</code>,{" "}
            <code>org:</code>, <code>license:</code>, <code>pushed:</code> and{" "}
            <code>forks:</code> work.
          </p>
          <form
            className="row"
            onSubmit={(e) => {
              e.preventDefault();
              search.mutate();
            }}
          >
            <input
              required
              aria-label="Search GitHub"
              placeholder="limit order book simulator"
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
            <select
              aria-label="GitHub language"
              value={language}
              onChange={(e) => setLanguage(e.target.value)}
            >
              <option value="">Any language</option>
              {["Python", "Rust", "C++", "C", "Julia", "R", "Java"].map(
                (value) => (
                  <option key={value}>{value}</option>
                ),
              )}
            </select>
            <select
              aria-label="GitHub minimum stars"
              value={stars}
              onChange={(e) => setStars(Number(e.target.value))}
            >
              {[0, 10, 100, 1000].map((value) => (
                <option key={value} value={value}>
                  {value ? value + "+ stars" : "Any stars"}
                </option>
              ))}
            </select>
            <button className="primary" disabled={search.isPending}>
              <Search />
              {search.isPending ? "Searching…" : "Search GitHub"}
            </button>
          </form>
          <form
            className="row"
            onSubmit={(e) => {
              e.preventDefault();
              lookup.mutate();
            }}
          >
            <input
              required
              pattern="[A-Za-z0-9\-]+/[A-Za-z0-9._\-]+"
              aria-label="Repository owner and name"
              placeholder="owner/repository"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
            <button disabled={lookup.isPending}>Open repository</button>
          </form>
        </section>
        <section className="panel pad stack">
          <h2>Public stars</h2>
          <p className="muted">
            Import an account’s public stars without signing in. This is
            separate from your local bookmarks and never changes anything on
            GitHub.
          </p>
          <form
            className="row"
            onSubmit={(e) => {
              e.preventDefault();
              stargazer.mutate(username.trim());
            }}
          >
            <input
              required
              pattern="[A-Za-z0-9][A-Za-z0-9\-]{0,38}"
              aria-label="GitHub username"
              placeholder="GitHub username"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
            />
            <button disabled={stargazer.isPending}>
              <Star />
              {stargazer.isPending ? "Importing…" : "Import stars"}
            </button>
          </form>
          {overview?.stars.map((account) => (
            <div className="between" key={account.username}>
              <button
                type="button"
                onClick={() =>
                  show({
                    scope: "stars",
                    reference: account.username,
                    title: `Public stars of ${account.username}`,
                  })
                }
              >
                {account.username} · {precise(account.count)}
              </button>
              <span className="row muted">
                imported {ago(account.imported_at)}
                {account.truncated && " · first 1,000 only"}
                <button
                  type="button"
                  disabled={stargazer.isPending}
                  onClick={() => stargazer.mutate(account.username)}
                >
                  Refresh
                </button>
                <button
                  type="button"
                  className="icon"
                  aria-label={"Remove stars of " + account.username}
                  onClick={() => forget.mutate(account.username)}
                >
                  <X />
                </button>
              </span>
            </div>
          ))}
        </section>
      </div>
      {error && <p role="alert">{describeError(error)}</p>}
      {scope && (
        <>
          <h2>{scope.title}</h2>
          <Browse
            key={scope.scope + (scope.reference ?? "") + scope.ids?.[0]}
            scope={scope}
            filters={filters}
            page={page}
            change={(next: Required<Filters>, nextPage = 1) => {
              setFilters(next);
              setPage(nextPage);
            }}
            placeholder="Filter these results…"
            empty={<p>No repositories here.</p>}
          />
        </>
      )}
    </div>
  );
}
