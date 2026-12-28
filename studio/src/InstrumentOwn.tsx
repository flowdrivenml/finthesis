/** What is the person's own on the Instruments page: ticks, bookmarks, and the data
 * they have. It is read once for the page, and no source is asked by any of it. */
import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bookmark } from "lucide-react";
import { api, post, type Workspace } from "./api";
import { useDownloads } from "./downloads";
import { dates } from "./myData";
import { UseInNotebook } from "./MyDataSet";
import { projectTitle } from "./names";
import { MOST, type Item, type Kind } from "./order";
import OrderPanel, { type Order } from "./OrderPanel";
import { link } from "./report";
import type { components } from "./schema";
import { useThen } from "./then";
import "./MyData.css";

type Schema = components["schemas"];
type OnPage = Schema["MineOnPage"];
type Saved = Schema["MineSaved"];
type ItemData = Schema["ItemData"];
type ItemQuestion = Schema["ItemQuestion"];

export type Only = "" | "saved" | "mine";
/** One row of any of the lists: how it is named, and how its data can be had. */
export type One = {
  exchange: string;
  section: string;
  symbol: string;
  name: string;
  /** "Binance", or the list for a stock. */
  where: string;
  type: string;
  data: "order" | "page" | "none";
};
type Key = Pick<One, "exchange" | "section" | "symbol">;

export const keyOf = (one: Key) =>
  [one.exchange, one.section, one.symbol].join("~");
const itemOf = ({ exchange, section, symbol }: Key): Item => ({
  exchange,
  section,
  symbol,
});

/** What is asked for first: trades, or the only kind there is of it. */
const usualKind = (type: string): Kind =>
  type === "option"
    ? "option-trades"
    : type === "stocks" || type === "etfs"
      ? "bars"
      : "trades";
const usualOrder = (ones: One[]): Order => ({
  items: ones.map(itemOf),
  kinds: [...new Set(ones.map((one) => usualKind(one.type)))],
});

/** An open panel: for one row, or for all that are ticked. */
type Open = Omit<Order, "items"> & { items?: Item[] };

export function useOwn(workspace: Workspace) {
  const client = useQueryClient();
  const mine = useQuery({
    queryKey: ["instrument-mine"],
    queryFn: ({ signal }) => api<OnPage>("/instruments/mine", signal),
  });
  const { jobs } = useDownloads();
  const done = jobs.filter((job) => job.state === "done").length;
  const before = useRef(done);
  useEffect(() => {
    if (done > before.current)
      void client.invalidateQueries({
        predicate: ({ queryKey }) =>
          ["instrument-mine", "instrument-data", "order-plan"].includes(
            String(queryKey[0]),
          ),
      });
    before.current = done;
  }, [done, client]);
  const mark = useMutation({
    mutationFn: ({ one, saved }: { one: Key; saved: boolean }) =>
      post<Saved[]>("/instruments/saved", { ...itemOf(one), saved }),
    onSuccess: (saved) => {
      client.setQueryData<OnPage>(["instrument-mine"], (old) => ({
        here: old?.here ?? [],
        saved,
      }));
      if (new URLSearchParams(location.search).get("view") === "saved")
        void client.invalidateQueries({
          predicate: ({ queryKey }) =>
            ["instruments", "instrument-market"].includes(String(queryKey[0])),
        });
    },
  });
  const [picked, setPicked] = useState<ReadonlyMap<string, One>>(new Map());
  const [panel, setPanel] = useState<Open>();
  const [using, setUsing] = useState("");
  const pick = (one: One) => {
    const next = new Map(picked);
    if (!next.delete(keyOf(one))) next.set(keyOf(one), one);
    setPicked(next);
    if (!next.size && panel && !panel.items) setPanel(undefined);
  };
  return {
    workspace,
    saved: mine.data?.saved ?? [],
    isSaved: new Set(mine.data?.saved.map(keyOf)),
    has: new Set(mine.data?.here.map(keyOf)),
    error: mark.error,
    mark: mark.mutate,
    picked,
    pick,
    clear: () => {
      setPicked(new Map());
      if (panel && !panel.items) setPanel(undefined);
    },
    panel,
    order: (order: Order) => setPanel(order),
    orderPicked: (more: Partial<Order> = {}) => {
      const { kinds } = usualOrder([...picked.values()]);
      setPanel({ kinds, ...more });
    },
    close: () => setPanel(undefined),
    /** The row whose details open on "use it in a notebook". */
    using,
    use: setUsing,
  };
}
export type Own = ReturnType<typeof useOwn>;

/** All, Saved, or With my data. */
export function Views({
  only,
  change,
}: {
  only: Only;
  change: (only: Only) => void;
}) {
  return (
    <div className="in-views" role="group" aria-label="Which instruments">
      {(
        [
          ["", "All"],
          ["saved", "Saved"],
          ["mine", "With my data"],
        ] as const
      ).map(([value, label]) => (
        <button
          key={value}
          type="button"
          aria-pressed={only === value}
          onClick={() => change(value)}
        >
          {label}
        </button>
      ))}
    </div>
  );
}

/** Saved instruments that no list has any more, and words for an empty view. */
export function NothingOrGone({
  only,
  own,
  here,
  empty,
}: {
  only: Only;
  own: Own;
  /** Whether a saved one belongs to the list on show. */
  here: (exchange: string) => boolean;
  empty: boolean;
}) {
  const gone =
    only === "saved"
      ? own.saved.filter((one) => !one.listed && here(one.exchange))
      : [];
  if (!only || (!gone.length && !empty)) return null;
  if (!gone.length)
    return (
      <p className="muted">
        {only === "saved"
          ? "Use the bookmark on a row to keep an instrument here. The list stays on this computer."
          : "Instruments that you have data of appear here."}
      </p>
    );
  return (
    <section className="panel pad" aria-label="No longer in the list">
      <h2>No longer in the list</h2>
      <ul className="in-gone">
        {gone.map((one) => (
          <li key={keyOf(one)}>
            <span>
              {one.name} <span className="muted mono">{one.symbol}</span>{" "}
              <span className="muted">{one.exchange}</span>
            </span>
            <button
              type="button"
              onClick={() => own.mark({ one, saved: false })}
            >
              Remove
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

const idOf = (one: Key) => "in-row-" + keyOf(one).replace(/\s/g, "_");

/** The first cell of a row: tick, name, and what can be done with it. */
export function NameCell({
  own,
  one,
  current,
  show,
  children,
}: {
  own: Own;
  one: One;
  current: boolean;
  show: () => void;
  children: React.ReactNode;
}) {
  const key = keyOf(one);
  const id = idOf(one);
  const saved = own.isSaved.has(key);
  const has = own.has.has(key);
  const get = () =>
    one.data === "order" ? own.order(usualOrder([one])) : show();
  return (
    <td>
      <div className="in-cell">
        <label className="in-tick" onClick={(e) => e.stopPropagation()}>
          <input
            type="checkbox"
            aria-label={`Select ${one.name}, ${one.where}`}
            checked={own.picked.has(key)}
            onChange={() => own.pick(one)}
          />
        </label>
        <button id={id} className="in-name" aria-current={current || undefined}>
          {children}
          {has && <span className="in-have">You have data</span>}
        </button>
        <span className="in-tools" onClick={(e) => e.stopPropagation()}>
          <span>
            {one.data === "none" && !has ? (
              <>
                <small className="muted">No source yet</small>
                <AskForIt one={one} by={id} />
              </>
            ) : (
              <>
                <button type="button" aria-describedby={id} onClick={get}>
                  Get data
                </button>
                <button
                  type="button"
                  aria-describedby={id}
                  onClick={() => {
                    if (!has) {
                      if (one.data === "order")
                        own.order({ ...usualOrder([one]), then: "notebook" });
                      else show();
                      return;
                    }
                    show();
                    own.use(key);
                  }}
                >
                  Notebook
                </button>
              </>
            )}
          </span>
          <button
            type="button"
            className="icon in-mark"
            aria-label="Saved"
            aria-describedby={id}
            aria-pressed={saved}
            title={saved ? "Saved. Click to remove" : "Save"}
            onClick={() => own.mark({ one, saved: !saved })}
          >
            <Bookmark fill={saved ? "currentColor" : "none"} />
          </button>
        </span>
      </div>
    </td>
  );
}

/** A filled-in GitHub form that the person reads and sends there, or not. */
function AskForIt({ one, by }: { one: One; by?: string }) {
  const { address } = link({
    kind: "idea",
    title: `Data of ${one.name} from ${one.where}`,
    happened: `I would like historical data of ${one.name} (${one.symbol}, ${one.type}) from ${one.where}. FinThesis has no source for it yet.`,
    expected:
      "A Get data button on this instrument. If you know a source, please name it here.",
    steps: "",
    details: "",
  });
  return (
    <a
      className="button"
      href={address}
      target="_blank"
      rel="noreferrer"
      aria-describedby={by}
      title="Opens a filled-in request on GitHub. You check it and send it yourself."
    >
      Ask for it
    </a>
  );
}

/** What to do with all that are ticked, wherever they are. */
export function PickedBar({ own, here }: { own: Own; here: Set<string> }) {
  const all = [...own.picked];
  if (!all.length) return null;
  const hidden = all.filter(([key]) => !here.has(key)).length;
  const orderable = all.filter(([, one]) => one.data === "order").length;
  const many = all.length > MOST;
  return (
    <div className="in-picked" role="region" aria-label="Chosen instruments">
      <span role="status">
        <strong>{all.length} chosen</strong>
        {hidden > 0 && `, ${hidden} not on this page now`}
        {many && `. At most ${MOST} at once`}
      </span>
      <button
        type="button"
        className="primary"
        disabled={many || !orderable}
        onClick={() => own.orderPicked()}
      >
        Get data for {all.length}
      </button>
      <button
        type="button"
        disabled={orderable < 2 || all.length > 5}
        title="For 2 to 5 instruments that have bars"
        onClick={() =>
          own.orderPicked({
            kinds: ["bars"],
            compare: true,
            // OKX's files have one-minute bars alone.
            interval: all.some(([, one]) => one.exchange === "okx")
              ? "1m"
              : "1h",
          })
        }
      >
        Compare in a notebook
      </button>
      <button type="button" onClick={own.clear}>
        Clear
      </button>
    </div>
  );
}

/** The ordering panel, when one is open. */
export function OwnPanel({ own, here }: { own: Own; here: Set<string> }) {
  if (!own.panel) return null;
  const { items, ...rest } = own.panel;
  const ones = [...own.picked];
  return (
    <OrderPanel
      // Ticking one more keeps what was chosen in the panel; another row does not.
      key={items ? JSON.stringify(items) : rest.compare ? "compare" : "picked"}
      order={{ ...rest, items: items ?? ones.map(([, one]) => itemOf(one)) }}
      hidden={items ? 0 : ones.filter(([key]) => !here.has(key)).length}
      workspace={own.workspace}
      close={own.close}
    />
  );
}

/** On the details: each kind of data, what is here of it, and Use or Get. */
export function DataPart({ own, one }: { own: Own; one: One }) {
  const key = keyOf(one);
  const [use, setUse] = useState("");
  const found = useQuery({
    queryKey: ["instrument-data", key],
    queryFn: ({ signal }) =>
      api<ItemData>(
        "/get-data/order/item?" + new URLSearchParams(itemOf(one)),
        signal,
      ),
  });
  const data = found.data;
  // "Notebook" on the row: the first set there is, ready to be used.
  const asked = own.using === key && data?.here[0]?.id;
  useEffect(() => {
    if (!asked) return;
    setUse(asked);
    own.use("");
  }, [asked, own]);
  if (found.error) return <p role="alert">{found.error.message}</p>;
  if (!data) return <p role="status">Reading what you have…</p>;
  const kinds = [
    ...new Set([
      ...data.kinds.map((kind) => kind.id as string),
      ...data.here.map((held) => held.kind),
    ]),
  ];
  return (
    <section className="in-data" aria-label="Data">
      <h3>Data</h3>
      {!kinds.length && (
        <div className="between">
          <span className="muted">No source yet</span>
          <AskForIt one={one} />
        </div>
      )}
      <ul>
        {kinds.map((id) => {
          const offers = data.kinds.filter((kind) => kind.id === id);
          const direct = offers.find((kind) => !kind.path);
          const name = offers[0]?.name ?? id;
          return (
            <li key={id} aria-label={name}>
              <div>
                <span>
                  <strong>{name}</strong>
                  {offers.map((offer) => (
                    <small
                      key={offer.source_name + offer.path}
                      className="muted"
                    >
                      {offer.sure
                        ? offer.source_name
                        : `${offer.source_name} may have it`}
                      {offer.price && `, ${offer.price.toLowerCase()}`}
                    </small>
                  ))}
                </span>
                {direct ? (
                  <button
                    type="button"
                    aria-label={"Get " + name.toLowerCase()}
                    onClick={() =>
                      own.order({ items: [itemOf(one)], kinds: [direct.id] })
                    }
                  >
                    Get
                  </button>
                ) : (
                  offers.slice(0, 1).map((offer) => (
                    <button
                      key={offer.path}
                      type="button"
                      title="Its own page, with its rules and its list"
                      onClick={() => own.workspace.navigate(offer.path!)}
                    >
                      Open {offer.source_name}
                    </button>
                  ))
                )}
              </div>
              {data.here
                .filter((held) => held.kind === id)
                .map((held) => (
                  <div key={held.id}>
                    <small className="in-have">
                      {[
                        held.step && `Every ${held.step}`,
                        held.first && held.last
                          ? dates({ first: held.first, last: held.last })
                          : "You have some",
                      ]
                        .filter(Boolean)
                        .join(", ")}
                    </small>
                    <button
                      type="button"
                      aria-label={`Use ${name.toLowerCase()} in a notebook`}
                      aria-expanded={use === held.id}
                      onClick={() => setUse(use === held.id ? "" : held.id)}
                    >
                      Use
                    </button>
                  </div>
                ))}
              {data.here.some(
                (held) => held.kind === id && held.id === use,
              ) && <UseSet key={use} id={use} workspace={own.workspace} />}
            </li>
          );
        })}
      </ul>
      {!!data.questions?.length && (
        <Questions own={own} one={one} questions={data.questions} />
      )}
    </section>
  );
}

/** A click says what a question needs. Nothing is asked or downloaded by it. */
function Questions({
  own,
  one,
  questions,
}: {
  own: Own;
  one: One;
  questions: ItemQuestion[];
}) {
  const [open, setOpen] = useState("");
  const { navigate, projects, project } = own.workspace;
  const [chosen, remember] = useThen();
  const client = useQueryClient();
  const inProject = chosen.project || project || projects[0]?.id || "";
  const make = useMutation({
    mutationFn: (q: ItemQuestion) =>
      post<Schema["OrderOpened"]>("/get-data/order/notebook", {
        items: [itemOf(one)],
        kinds: q.needs.map((need) => need.kind),
        first: q.first,
        last: q.last,
        interval: q.interval,
        project: inProject,
        editor: chosen.editor,
        question: q.id,
      }),
    onSuccess: (made) => {
      void client.invalidateQueries({ queryKey: ["projects"] });
      navigate(
        `/notebooks/${made.project}?show=${encodeURIComponent("notebooks/" + made.notebook)}`,
      );
    },
  });
  return (
    <section className="in-ask" aria-label="Start with a question">
      <h3>Start with a question</h3>
      <ul>
        {questions.map((q) => (
          <li key={q.id} aria-label={q.ask}>
            <button
              type="button"
              aria-expanded={open === q.id}
              onClick={() => {
                make.reset();
                setOpen(open === q.id ? "" : q.id);
              }}
            >
              {q.ask}
            </button>
            {open === q.id && (
              <div className="in-needs">
                <p className="muted">{q.about}</p>
                <p>It needs {dates({ first: q.first, last: q.last })}:</p>
                <ul>
                  {q.needs.map((need) => (
                    <li key={need.kind}>
                      <span>
                        {need.name}
                        {need.kind === "bars" && `, every ${q.interval}`}
                      </span>
                      <small className={need.here ? "in-have" : "muted"}>
                        {need.here
                          ? `You have ${need.here} of ${need.days} days`
                          : "Not here yet"}
                      </small>
                    </li>
                  ))}
                </ul>
                {q.state !== "get" &&
                  (projects.length ? (
                    <div className="row">
                      <select
                        aria-label="Project"
                        value={inProject}
                        onChange={(e) => remember({ project: e.target.value })}
                      >
                        {projects.map((item) => (
                          <option key={item.id} value={item.id}>
                            {projectTitle(item, projects)}
                          </option>
                        ))}
                      </select>
                      <select
                        aria-label="Notebook type"
                        value={chosen.editor}
                        onChange={(e) =>
                          remember({
                            editor: e.target.value as typeof chosen.editor,
                          })
                        }
                      >
                        <option value="marimo">Marimo</option>
                        <option value="jupyter">Jupyter</option>
                      </select>
                    </div>
                  ) : (
                    <p className="muted">
                      A notebook belongs to a project, and you have none yet.{" "}
                      <button
                        type="button"
                        onClick={() => navigate("/projects?new=notebook")}
                      >
                        Create a project
                      </button>
                    </p>
                  ))}
                <div className="row">
                  {q.state !== "get" && !!projects.length && (
                    <button
                      type="button"
                      className="primary"
                      disabled={make.isPending}
                      onClick={() => make.mutate(q)}
                    >
                      {q.state === "ready"
                        ? "Open the notebook"
                        : "Open it with these days"}
                    </button>
                  )}
                  {q.state !== "ready" && (
                    <button
                      type="button"
                      className={q.state === "get" ? "primary" : undefined}
                      onClick={() =>
                        own.order({
                          items: [itemOf(one)],
                          kinds: q.needs.map((need) => need.kind),
                          interval: q.interval,
                          first: q.first,
                          last: q.last,
                          question: { id: q.id, ask: q.ask },
                        })
                      }
                    >
                      Get what is missing
                    </button>
                  )}
                </div>
                {make.error && <p role="alert">{make.error.message}</p>}
              </div>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

function UseSet({ id, workspace }: { id: string; workspace: Workspace }) {
  const about = useQuery({
    queryKey: ["my-data", "about", id],
    queryFn: ({ signal }) =>
      api<Schema["MyAbout"]>(
        "/my-data/about?" + new URLSearchParams({ id }),
        signal,
      ),
  });
  if (about.error) return <p role="alert">{about.error.message}</p>;
  if (!about.data) return <p role="status">Opening…</p>;
  return <UseInNotebook about={about.data} workspace={workspace} />;
}
