/** OpenBB brings many sources together. Studio only helps to find and install it. */
import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api, post, type Workspace } from "./api";
import type { components } from "./schema";
import { openbb } from "./sources";

type Schema = components["schemas"];

export default function OpenBB({ project, projects, navigate }: Workspace) {
  const [search, setSearch] = useState("");
  const [chosen, choose] = useState("");
  const [into, setInto] = useState(project);
  const [editor, setEditor] = useState("marimo");
  const [name, setName] = useState("openbb");
  const environments = useQuery({
    queryKey: ["environments"],
    queryFn: ({ signal }) =>
      api<Schema["EnvironmentSummary"][]>("/environments", signal),
  });
  // The standard environment is FinThesis's own, so it is never offered.
  const own = (environments.data ?? []).filter((e) => e.id !== "standard");
  const environment = own.find((e) => e.id === chosen) ?? own[0];
  const detail = useQuery({
    queryKey: ["environments", environment?.id],
    queryFn: ({ signal }) =>
      api<Schema["EnvironmentDetails"]>(
        "/environments/" + environment!.id,
        signal,
      ),
    enabled: !!environment,
  });
  const version = detail.data?.packages.find(
    (p) => p.name.toLowerCase() === "openbb",
  )?.version;
  const start = useMutation({
    mutationFn: () =>
      post<Schema["OpenBBStarted"]>("/data-sources/openbb/notebook", {
        project: into,
        name,
        editor,
        environment: environment!.id,
      }),
  });
  const q = search.trim().toLowerCase();
  const groups = openbb
    .map((g) => ({
      ...g,
      sources: g.sources.filter(
        (s) => !q || `${s.name} ${s.about} ${g.name}`.toLowerCase().includes(q),
      ),
    }))
    .filter((g) => g.sources.length);
  return (
    <div className="stack ds-page">
      <section className="panel pad stack ds-thanks" aria-label="Thank you">
        <h1>Thank you, OpenBB</h1>
        <p>
          Everything on this page exists because of the OpenBB team and its
          contributors. They connected all these sources and shared the work
          with everyone. FinThesis only helps you find it.
        </p>
        <div className="row">
          <a
            className="button primary"
            href="https://github.com/OpenBB-finance/OpenBB"
            target="_blank"
            rel="noreferrer"
          >
            Star OpenBB on GitHub
          </a>
          <a
            className="button"
            href="https://openbb.co"
            target="_blank"
            rel="noreferrer"
          >
            Visit their website
          </a>
        </div>
      </section>

      <section className="panel pad stack" aria-label="Install">
        {environments.error && <p role="alert">{environments.error.message}</p>}
        {environments.isPending ? (
          <p role="status">Finding your environments…</p>
        ) : !environment ? (
          <>
            <strong>OpenBB is not installed yet</strong>
            <p>
              It is optional and goes into an environment of your own, never
              FinThesis's. Create one first.
            </p>
            <button type="button" onClick={() => navigate("/environments")}>
              Create an environment
            </button>
          </>
        ) : (
          <>
            <label>
              Environment{" "}
              <select
                value={environment.id}
                onChange={(e) => choose(e.target.value)}
              >
                {own.map((e) => (
                  <option key={e.id} value={e.id}>
                    {e.name} (Python {e.python})
                  </option>
                ))}
              </select>
            </label>
            {detail.error && <p role="alert">{detail.error.message}</p>}
            {detail.isPending ? (
              <p role="status">Reading the environment…</p>
            ) : version ? (
              <>
                <strong>
                  OpenBB {version} is installed in {environment.name}
                </strong>
                <form
                  className="row"
                  onSubmit={(e) => {
                    e.preventDefault();
                    start.mutate();
                  }}
                >
                  <select
                    aria-label="Notebook project"
                    value={into}
                    onChange={(e) => setInto(e.target.value)}
                    required
                  >
                    <option value="">Choose a project</option>
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                  <select
                    aria-label="Notebook type"
                    value={editor}
                    onChange={(e) => setEditor(e.target.value)}
                  >
                    <option value="marimo">marimo</option>
                    <option value="jupyterlab">JupyterLab</option>
                  </select>
                  <input
                    aria-label="Notebook name"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    required
                  />
                  <button disabled={start.isPending}>Use in a notebook</button>
                </form>
                {start.error && <p role="alert">{start.error.message}</p>}
                {start.data && (
                  <p role="status">
                    Created {start.data.notebook}.{" "}
                    <button
                      type="button"
                      onClick={() => navigate("/notebooks")}
                    >
                      Open Notebooks
                    </button>
                  </p>
                )}
              </>
            ) : (
              <>
                <strong>OpenBB is not installed in {environment.name}</strong>
                <p>
                  It is optional. Studio installs the official package from PyPI
                  after you review and confirm the change. It needs Python 3.10
                  or newer and includes all the sources below.
                </p>
                <button
                  type="button"
                  className="primary"
                  onClick={() =>
                    navigate(
                      `/environments?environment=${environment.id}&add=openbb`,
                    )
                  }
                >
                  Install OpenBB
                </button>
              </>
            )}
          </>
        )}
      </section>

      <div className="between ds-head">
        <h2>What OpenBB brings together</h2>
        <input
          type="search"
          aria-label="Search OpenBB sources"
          placeholder="Search, for example inflation"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
      </div>
      <p className="muted">
        Some sources need a free key of your own. Studio never asks for, reads
        or stores it; see{" "}
        <a
          href="https://docs.openbb.co/odp/python/settings/authorization"
          target="_blank"
          rel="noreferrer"
        >
          OpenBB's documentation on keys
        </a>
        .
      </p>
      {groups.map((g) => (
        <section key={g.name} aria-label={g.name}>
          <h3>{g.name}</h3>
          <ul className="ds-index panel">
            {g.sources.map((s) => (
              <li key={s.name}>
                <strong>{s.name}</strong>
                <span>{s.about}</span>
                <small className={s.key === "Free" ? "muted" : "ds-key"}>
                  {s.key}
                </small>
                <a
                  href={s.website}
                  target="_blank"
                  rel="noreferrer"
                  aria-label={s.name + " website"}
                >
                  Website
                </a>
              </li>
            ))}
          </ul>
        </section>
      ))}
      {!groups.length && (
        <p className="muted">No source matches. Try a broader word.</p>
      )}
    </div>
  );
}
