/** The page of a source that has its own list of markets. Nothing is asked of
 * the source until a button is pressed. */
import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { X } from "lucide-react";
import { api, post, type Workspace } from "./api";
import { Line } from "./downloads";
import { projectTitle } from "./names";
import { RulesText } from "./SourceRules";
import type { components } from "./schema";
import Typed from "./Typed";
import { InsideOf } from "./WhatsInside";
import "./GetData.css";
import "./MoreSource.css";

type Schema = components["schemas"];
type State = Schema["SourceState"];
type Markets = Schema["SourceMarkets"];
type Plan = Schema["SourcePlan"];
type Job = Schema["GetJob"];

const yesterday = () =>
  new Date(Date.now() - 86_400_000).toISOString().slice(0, 10);

const amount = (bytes: number) =>
  !bytes
    ? "0 KB"
    : bytes >= 1e9
      ? (bytes / 1e9).toFixed(1) + " GB"
      : bytes >= 1e6
        ? (bytes / 1e6).toFixed(1) + " MB"
        : Math.max(1, Math.ceil(bytes / 1e3)) + " KB";

const lasting = (seconds: number) =>
  seconds < 90
    ? `about ${seconds} ${seconds === 1 ? "second" : "seconds"}`
    : seconds < 5400
      ? `about ${Math.round(seconds / 60)} minutes`
      : `about ${(seconds / 3600).toFixed(1)} hours`;

/** A link written out in a sentence becomes a link. */
function Linked({ text }: { text: string }) {
  return (
    <>
      {text.split(/(https:\/\/\S+[^\s.,;)])/).map((part, i) =>
        i % 2 ? (
          <a key={i} href={part} target="_blank" rel="noreferrer">
            {part}
          </a>
        ) : (
          part
        ),
      )}
    </>
  );
}

export default function MoreSource({
  id,
  website,
  ...workspace
}: Workspace & { id: string; website: string }) {
  const state = useQuery({
    queryKey: ["source", id],
    queryFn: ({ signal }) => api<State>("/get-data/more/" + id, signal),
  });
  if (state.error)
    return (
      <p role="alert" className="panel pad">
        {state.error.message}
      </p>
    );
  if (!state.data) return <p role="status">Opening…</p>;
  return (
    <Page
      {...workspace}
      id={id}
      website={website}
      state={state.data}
      key={id}
    />
  );
}

function Page({
  id,
  website,
  state,
  navigate,
  projects,
  project,
}: Workspace & { id: string; website: string; state: State }) {
  const { info } = state;
  const client = useQueryClient();
  const params = new URLSearchParams(location.search);
  // Arriving from Get data keeps what was chosen there.
  const data =
    info.data.find((d) => d.id === params.get("data"))?.id ?? info.data[0].id;
  const venues = (info.venues ?? []).filter(
    (v) => !v.data?.length || v.data.includes(data),
  );
  const venue =
    venues.find((v) => v.id === params.get("venue"))?.id ?? venues[0]?.id ?? "";
  const from = params.get("from") ?? yesterday();
  const to = params.get("to") ?? from;
  const [search, setSearch] = useState(params.get("find") ?? "");
  const [chosen, setChosen] = useState<string[]>([]);
  const [refresh, setRefresh] = useState(false);
  const [yes, setYes] = useState(false);
  // Where asking which files exist costs money too.
  const [mayAsk, setMayAsk] = useState(false);
  const [then, setThen] = useState<"notebook" | "download">("notebook");
  const [picked, setProject] = useState("");
  // Projects can arrive after the page is drawn.
  const inProject = picked || project || projects[0]?.id || "";
  const [editor, setEditor] = useState<"marimo" | "jupyter">("marimo");
  const [login, setLogin] = useState("");
  // Nothing is asked of a source with rules until they are accepted.
  const barred = !!info.rules && !state.accepted;
  const keyless = !!info.key_required && !state.connected;

  function set(changes: Record<string, string>) {
    const next = new URLSearchParams(location.search);
    for (const [name, value] of Object.entries(changes)) next.set(name, value);
    navigate(`/data-sources/${id}?${next}`);
  }

  const listed = useQuery({
    queryKey: ["source-markets", id, venue, data, search],
    queryFn: ({ signal }) =>
      api<Markets>(
        `/get-data/more/${id}/markets?` +
          new URLSearchParams({ venue, data, search }),
        signal,
      ),
    enabled: !info.searches,
  });
  const read = useMutation({
    mutationFn: () =>
      post<Markets>(`/get-data/more/${id}/markets`, { venue, data, search }),
    onSuccess: () =>
      client.invalidateQueries({ queryKey: ["source-markets", id] }),
  });
  // A search shows its own answer; a whole list is read once and then filtered.
  const list = info.searches ? read.data : listed.data;
  const request = {
    venue,
    data,
    symbols: chosen,
    first: from,
    last: to,
    refresh,
  };
  // A plan belongs to what was asked; changing the form puts it away.
  const asked = JSON.stringify(request);
  const plan = useMutation({
    mutationFn: async () => ({
      asked,
      plan: await post<Plan>(`/get-data/more/${id}/plan`, {
        ...request,
        login,
        yes: mayAsk,
      }),
    }),
    onSettled: () => setMayAsk(false),
  });
  const shown = plan.data?.asked === asked ? plan.data.plan : undefined;
  const queue = useQuery({
    queryKey: ["get-data-queue"],
    queryFn: ({ signal }) => api<{ jobs: Job[] }>("/get-data/queue", signal),
    refetchInterval: (query) =>
      query.state.data?.jobs.some((job) =>
        ["queued", "running"].includes(job.state ?? ""),
      )
        ? 1000
        : false,
  });
  const catalogue = useQuery({
    queryKey: ["get-data"],
    queryFn: ({ signal }) => api<Schema["GetCatalogue"]>("/get-data", signal),
    staleTime: Infinity,
  });
  const refreshQueue = () =>
    client.invalidateQueries({ queryKey: ["get-data-queue"] });
  const get = useMutation({
    mutationFn: () =>
      post<Job>(`/get-data/more/${id}/queue`, {
        ...request,
        then,
        project: then === "notebook" ? inProject : null,
        editor,
        login,
        yes,
      }),
    onSuccess: () => {
      // One yes is for one download.
      setYes(false);
      return refreshQueue();
    },
  });
  const act = useMutation({
    mutationFn: (path: string) => post("/get-data/queue/" + path),
    onSettled: refreshQueue,
  });
  const jobs = (queue.data?.jobs ?? []).filter((job) => job.source === id);
  // A finished download may have made a notebook the project lists don't know yet.
  const made = jobs.filter((job) => job.notebook).length;
  useEffect(() => {
    if (made) void client.invalidateQueries({ queryKey: ["projects"] });
  }, [made, client]);
  const toggle = (symbol: string) => {
    get.reset();
    setChosen(
      chosen.includes(symbol)
        ? chosen.filter((s) => s !== symbol)
        : [...chosen, symbol],
    );
  };
  const kind = info.data.find((d) => d.id === data)!;
  const where = venues.find((v) => v.id === venue);
  const ready =
    !barred &&
    !keyless &&
    !!chosen.length &&
    (then === "download" || !!inProject) &&
    (!info.cost || (yes && !!login));

  return (
    <div className="stack ds-page gd ms">
      <div className="between ds-head">
        <div>
          <h1>{info.name}</h1>
          <p className="muted">{info.about}</p>
        </div>
        <div className="row">
          <button type="button" onClick={() => navigate("/get-data")}>
            Get data
          </button>
          <a className="button" href={website} target="_blank" rel="noreferrer">
            Visit {info.name}
          </a>
        </div>
      </div>

      <section className="panel stack" aria-label="Before you use it">
        <p>
          <strong>{info.terms}</strong>{" "}
          <a href={info.terms_url} target="_blank" rel="noreferrer">
            Their terms
          </a>
          {" · "}
          <a href={info.docs_url} target="_blank" rel="noreferrer">
            Their documentation
          </a>
        </p>
        {(info.notes ?? []).map((note) => (
          <p key={note} className="muted">
            <Linked text={note} />
          </p>
        ))}
      </section>

      {info.rules && <Accept id={id} state={state} />}
      {info.takes_key && <Key id={id} state={state} barred={barred} />}
      {info.rules && !info.rules.revocable && (
        <Everything id={id} name={info.name} />
      )}

      <section className="panel gd-what" aria-label="What and when">
        <div className="gd-field">
          <span id="ms-data">Data</span>
          <div>
            <select
              aria-labelledby="ms-data"
              value={data}
              onChange={(e) => {
                setChosen([]);
                read.reset();
                set({ data: e.target.value });
              }}
            >
              {info.data.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
            <p className="muted">
              <small>{kind.about}</small>
            </p>
            <InsideOf
              source={id}
              kind={data}
              files={shown?.files || undefined}
              size={shown?.bytes || undefined}
              sets={shown?.symbols.length}
            />
          </div>
        </div>
        {!!venues.length && (
          <div className="gd-field">
            <span id="ms-venue">Exchange</span>
            <div className="row">
              <select
                aria-labelledby="ms-venue"
                value={venue}
                onChange={(e) => {
                  setChosen([]);
                  set({ venue: e.target.value });
                }}
              >
                {venues.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.name}
                  </option>
                ))}
              </select>
              {where?.since && (
                <small className="muted">
                  From {where.since}
                  {where.until && ` to ${where.until}`}
                </small>
              )}
              {where?.note && <small className="muted">{where.note}</small>}
            </div>
          </div>
        )}
        <div className="gd-field">
          <span id="ms-markets">Markets</span>
          <div>
            {!!chosen.length && (
              <ul className="gd-chosen" aria-label="Chosen markets">
                {chosen.map((symbol) => (
                  <li key={symbol}>
                    {symbol}
                    <button
                      type="button"
                      aria-label={"Remove " + symbol}
                      onClick={() => toggle(symbol)}
                    >
                      <X aria-hidden />
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {info.searches && (
              <form
                className="row"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!barred && !keyless) read.mutate();
                }}
              >
                <input
                  type="search"
                  aria-labelledby="ms-markets"
                  placeholder={
                    info.rules?.revocable
                      ? "Words of the question"
                      : "A symbol or a name, for example AAPL"
                  }
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
                <button
                  disabled={
                    barred || keyless || !search.trim() || read.isPending
                  }
                >
                  {read.isPending ? "Searching…" : "Search " + info.name}
                </button>
                <small className="muted">
                  {barred
                    ? "Accept the rules first."
                    : keyless
                      ? "Save your key first."
                      : `This asks ${info.name}.`}
                </small>
              </form>
            )}
            {!!list?.total && (
              <>
                {!info.searches && (
                  <Typed
                    type="search"
                    aria-labelledby="ms-markets"
                    placeholder="Search, for example BTC"
                    value={search}
                    change={setSearch}
                  />
                )}
                <ul className="ms-found" aria-label="Matching markets">
                  {(list.found ?? [])
                    .filter((m) => !chosen.includes(m.symbol))
                    .map((m, i, shown) => (
                      <li key={m.symbol}>
                        {m.group && m.group !== shown[i - 1]?.group && (
                          <p className="ms-question">{m.group}</p>
                        )}
                        <button type="button" onClick={() => toggle(m.symbol)}>
                          <span>{m.label}</span>
                          <small>{m.note || m.type}</small>
                        </button>
                      </li>
                    ))}
                </ul>
              </>
            )}
            {!info.searches && (
              <div className="row">
                <button
                  type="button"
                  disabled={read.isPending || barred}
                  onClick={() => read.mutate()}
                >
                  {read.isPending
                    ? "Reading…"
                    : listed.data?.total
                      ? "Read the list again"
                      : "Get the list of markets"}
                </button>
                <small className="muted">
                  {listed.data?.total
                    ? `${listed.data.total.toLocaleString()} markets, read ${listed.data.read}`
                    : `This asks ${info.name}.`}
                </small>
              </div>
            )}
            {read.error && <p role="alert">{read.error.message}</p>}
          </div>
        </div>
        <div className="gd-field">
          <span>Days</span>
          <div className="row">
            <label>
              From
              <input
                type="date"
                value={from}
                max={yesterday()}
                onChange={(e) =>
                  e.target.value &&
                  set({
                    from: e.target.value,
                    to: e.target.value > to ? e.target.value : to,
                  })
                }
              />
            </label>
            <label>
              To
              <input
                type="date"
                value={to}
                min={from}
                max={yesterday()}
                onChange={(e) =>
                  e.target.value && set({ from, to: e.target.value })
                }
              />
            </label>
            <small className="muted">{info.days_note}</small>
          </div>
        </div>
        <div className="gd-field">
          <span>Again</span>
          <label>
            <input
              type="checkbox"
              checked={refresh}
              onChange={(e) => setRefresh(e.target.checked)}
            />
            Ask again for days that are already here, in case they changed
          </label>
        </div>
        {info.takes_login && (
          <Login id={id} login={login} setLogin={setLogin} />
        )}
        <div className="gd-field">
          <span>Then</span>
          <div className="row">
            {(
              [
                ["notebook", "Use in a notebook"],
                ["download", "Just download"],
              ] as const
            ).map(([value, label]) => (
              <label key={value}>
                <input
                  type="radio"
                  name="then"
                  checked={then === value}
                  onChange={() => setThen(value)}
                />
                {label}
              </label>
            ))}
            {then === "notebook" &&
              (projects.length ? (
                <>
                  <select
                    aria-label="Project"
                    value={inProject}
                    onChange={(e) => setProject(e.target.value)}
                  >
                    {projects.map((item) => (
                      <option key={item.id} value={item.id}>
                        {projectTitle(item, projects)}
                      </option>
                    ))}
                  </select>
                  <select
                    aria-label="Notebook type"
                    value={editor}
                    onChange={(e) =>
                      setEditor(e.target.value as "marimo" | "jupyter")
                    }
                  >
                    <option value="marimo">Marimo</option>
                    <option value="jupyter">Jupyter</option>
                  </select>
                </>
              ) : (
                <span className="muted">
                  You have no project yet. Create one, or choose Just download.
                </span>
              ))}
          </div>
        </div>
        {shown && (
          <div className="ms-plan" role="region" aria-label="This download">
            <p>
              <strong>
                {shown.symbols.join(", ")}, {shown.first}
                {shown.last !== shown.first && ` to ${shown.last}`}
              </strong>
            </p>
            <p>
              {shown.files
                ? `${shown.files.toLocaleString()} ${shown.files === 1 ? "file" : "files"} to get. `
                : "Nothing to get: it is already here. "}
              {shown.days_here
                ? `${shown.days_here} of ${shown.days_wanted} days are here. `
                : ""}
              {!!shown.files &&
                (shown.bytes
                  ? `${amount(shown.bytes)}.`
                  : "The size is not known before it arrives.")}
              {shown.seconds
                ? ` It takes ${lasting(shown.seconds)} or more.`
                : ""}
            </p>
            {(shown.notes ?? []).map((note) => (
              <p key={note} className="muted">
                <Linked text={note} />
              </p>
            ))}
          </div>
        )}
        {info.cost && shown && (
          <div className="ms-cost">
            <p>
              <strong>{info.cost}</strong>{" "}
              <a href={info.cost_url} target="_blank" rel="noreferrer">
                Amazon&apos;s prices
              </a>
            </p>
            <label>
              <input
                type="checkbox"
                checked={yes}
                onChange={(e) => setYes(e.target.checked)}
              />
              Yes, download this and let Amazon charge my account
            </label>
          </div>
        )}
        {info.cost && !shown && (
          <div className="ms-cost">
            <p>
              <strong>{info.cost}</strong>{" "}
              <a href={info.cost_url} target="_blank" rel="noreferrer">
                Amazon&apos;s prices
              </a>
            </p>
            <label>
              <input
                type="checkbox"
                checked={mayAsk}
                onChange={(e) => setMayAsk(e.target.checked)}
              />
              Yes, ask Amazon which files there are. It charges for this too.
            </label>
          </div>
        )}
        <div className="row">
          <button
            type="button"
            disabled={
              !chosen.length ||
              plan.isPending ||
              (!!info.cost && (!mayAsk || !login))
            }
            onClick={() => plan.mutate()}
          >
            {plan.isPending ? "Looking…" : "Show what will be downloaded"}
          </button>
          <button
            type="button"
            className="primary"
            disabled={!shown || !ready || get.isPending}
            onClick={() => get.mutate()}
          >
            Get
          </button>
        </div>
        {plan.error && <p role="alert">{plan.error.message}</p>}
        {get.error && <p role="alert">{get.error.message}</p>}
      </section>

      {!!jobs.length && (
        <section className="panel" aria-label="Downloads">
          <h2>Downloads</h2>
          {act.error && <p role="alert">{act.error.message}</p>}
          <ul className="gd-jobs">
            {[...jobs].reverse().map((job) => (
              <Line
                key={job.id}
                job={job}
                kinds={catalogue.data?.kinds ?? []}
                act={(path) => act.mutate(job.id + "/" + path)}
                navigate={navigate}
              />
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

/** The person's own key, kept in the system's password store. */
function Key({
  id,
  state,
  barred,
}: {
  id: string;
  state: State;
  barred: boolean;
}) {
  const { info } = state;
  const client = useQueryClient();
  const [key, setKey] = useState("");
  const done = (next: State) => client.setQueryData(["source", id], next);
  const save = useMutation({
    mutationFn: () => post<State>(`/get-data/more/${id}/key`, { key }),
    onSuccess: done,
    // The page does not keep what was typed, whether it was accepted or not.
    onSettled: () => setKey(""),
  });
  const remove = useMutation({
    mutationFn: () => post<State>(`/get-data/more/${id}/key/remove`),
    onSuccess: done,
  });
  const error = save.error ?? remove.error;
  return (
    <details
      className="panel ms-key"
      open={info.key_required && !state.connected ? true : undefined}
    >
      <summary>
        {info.key_required
          ? state.connected
            ? "Your key is saved"
            : `Your ${info.name} key`
          : state.connected
            ? "Your key is saved: no request limit"
            : "No key needed. A free key removes the request limit"}
      </summary>
      {state.connected ? (
        <div className="row">
          {!state.kept && <span>It is forgotten when Studio closes.</span>}
          <button
            type="button"
            disabled={remove.isPending}
            onClick={() => remove.mutate()}
          >
            Remove key
          </button>
        </div>
      ) : (
        <form
          className="row"
          autoComplete="off"
          aria-label="Your key"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <label>
            Key
            <input
              type="password"
              autoComplete="new-password"
              value={key}
              onChange={(e) => setKey(e.target.value)}
              required
            />
          </label>
          <button disabled={save.isPending || barred}>
            {save.isPending ? "Checking…" : "Save key"}
          </button>
          <small className="muted">
            Kept in your system’s password store, never in a project.
          </small>
          {info.key_url && (
            <a href={info.key_url} target="_blank" rel="noreferrer">
              Get your key at {info.name}
            </a>
          )}
          {barred && <small>Accept the rules first.</small>}
        </form>
      )}
      {error && <p role="alert">{error.message}</p>}
    </details>
  );
}

/** The rules, with an empty box until the person has said yes. */
function Accept({ id, state }: { id: string; state: State }) {
  const client = useQueryClient();
  const rules = state.info.rules!;
  const done = (next: State) => client.setQueryData(["source", id], next);
  const accept = useMutation({
    mutationFn: () =>
      post<State>(`/get-data/more/${id}/rules`, { version: rules.version }),
    onSuccess: done,
  });
  const withdraw = useMutation({
    mutationFn: () => post<State>(`/get-data/more/${id}/rules/withdraw`),
    onSuccess: done,
  });
  const error = accept.error ?? withdraw.error;
  return (
    <section className="panel pad stack ms-rules" aria-label="Rules">
      <RulesText rules={rules} />
      {state.accepted ? (
        <div className="row">
          <span className="muted">You accepted this on {state.accepted}.</span>
          {rules.revocable && (
            <button
              type="button"
              disabled={withdraw.isPending}
              onClick={() => withdraw.mutate()}
            >
              Take it back
            </button>
          )}
        </div>
      ) : (
        <label className="row">
          <input
            type="checkbox"
            checked={accept.isPending}
            onChange={() => accept.mutate()}
          />
          {rules.agree}
        </label>
      )}
      {error && <p role="alert">{error.message}</p>}
    </section>
  );
}

/** One button for all of a source's data. It shows what goes before it goes. */
function Everything({ id, name }: { id: string; name: string }) {
  const client = useQueryClient();
  const look = useMutation({
    mutationFn: () =>
      api<Schema["Everything"]>(`/get-data/more/${id}/everything`),
  });
  const remove = useMutation({
    mutationFn: () =>
      post<Schema["Everything"]>(`/get-data/more/${id}/everything/delete`),
    onSuccess: () => {
      look.reset();
      return client.invalidateQueries();
    },
  });
  const found = look.data;
  const error = look.error ?? remove.error;
  return (
    <div className={"stack ms-everything" + (found ? " panel pad" : "")}>
      {!found && (
        <div className="row">
          <button type="button" onClick={() => look.mutate()}>
            Delete everything from {name}…
          </button>
        </div>
      )}
      {found && (
        <div role="region" aria-label="What will be deleted" className="stack">
          <p>
            <strong>
              {found.datasets.length}{" "}
              {found.datasets.length === 1 ? "dataset" : "datasets"},{" "}
              {found.files.toLocaleString()}{" "}
              {found.files === 1 ? "file" : "files"}, {amount(found.bytes)}
            </strong>
          </p>
          <ul>
            {found.datasets.map((dataset) => (
              <li key={dataset}>{dataset}</li>
            ))}
          </ul>
          <p>
            Originals and anything made from them go. Notebooks are kept, but
            outputs saved in them may still hold {name} data: clear those
            yourself.
          </p>
          <div className="row">
            <button
              type="button"
              className="danger"
              disabled={remove.isPending}
              onClick={() => remove.mutate()}
            >
              {remove.isPending ? "Deleting…" : "Delete it all"}
            </button>
            <button type="button" onClick={() => look.reset()}>
              Cancel
            </button>
          </div>
        </div>
      )}
      {remove.data && <p role="status">Deleted. Your notebooks are kept.</p>}
      {error && <p role="alert">{error.message}</p>}
    </div>
  );
}

/** A login that is already set up on this computer. Only its name is used. */
function Login({
  id,
  login,
  setLogin,
}: {
  id: string;
  login: string;
  setLogin: (name: string) => void;
}) {
  const logins = useQuery({
    queryKey: ["source-logins", id],
    queryFn: ({ signal }) =>
      api<string[]>(`/get-data/more/${id}/logins`, signal),
  });
  return (
    <div className="gd-field">
      <span id="ms-login">AWS login</span>
      <div>
        <select
          aria-labelledby="ms-login"
          value={login}
          onChange={(e) => setLogin(e.target.value)}
        >
          <option value="">Choose one</option>
          {(logins.data ?? []).map((name) => (
            <option key={name}>{name}</option>
          ))}
        </select>
        <p className="muted">
          <small>
            {logins.data && !logins.data.length
              ? "No AWS login is set up on this computer. Set one up with Amazon's own tool; never type keys here."
              : "A login already set up on this computer. Studio never asks for or keeps AWS keys."}
          </small>
        </p>
        {logins.error && <p role="alert">{logins.error.message}</p>}
      </div>
    </div>
  );
}
