/** The one panel that every Get button opens: what, when, how much, and then.
 * Choosing asks no source; "Check the size" does. */
import { useEffect, useRef, useState } from "react";
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { X } from "lucide-react";
import { api, post, type Workspace } from "./api";
import { Line as Download, useDownloads, type Job } from "./downloads";
import { manyDates, type Days } from "./myData";
import { projectTitle } from "./names";
import {
  FEW,
  ONE_DAY,
  between,
  bytes,
  days as daysOf,
  getLabel,
  isDay,
  isMuch,
  next,
  ranges,
  size,
  standardOf,
  totals,
  usual,
  type Ask,
  type Check,
  type Item,
  type Kind,
  type Line,
  type Plan,
} from "./order";
import type { components } from "./schema";
import { NeedsProgram, formatNames, type Format } from "./StandardFormat";
import { useThen } from "./then";
import WhatsInside from "./WhatsInside";
import "./OrderPanel.css";

type Opened = components["schemas"]["OrderOpened"];
type Interval = NonNullable<Ask["interval"]>;

export type Order = {
  items: Item[];
  kinds: Kind[];
  interval?: string;
  /** Certain days, such as the missing ones, and what to call them. */
  days?: { name: string; runs: Days[] };
  /** The dates to begin with. */
  first?: string;
  last?: string;
  /** What is meant to happen then, whatever was chosen the last time. */
  then?: "notebook" | "download";
  /** One notebook with the prices of all of them on one chart. */
  compare?: boolean;
  /** The question that the notebook asks. It decides what is needed. */
  question?: { id: string; ask: string };
};

type Props = {
  order: Order;
  workspace: Workspace;
  close: () => void;
  /** Says how many of the chosen are on another page or filtered out. */
  hidden?: number;
};

export default function OrderPanel({ order, workspace, close, hidden }: Props) {
  const { navigate, projects, project } = workspace;
  const client = useQueryClient();
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);

  const [quick] = useState(ranges);
  const [kinds, setKinds] = useState(order.kinds);
  const [every, setEvery] = useState((order.interval ?? "1m") as Interval);
  const certain = order.days;
  const [when, setWhen] = useState(() =>
    certain
      ? { ...between(certain.runs), name: certain.name }
      : order.first && order.last
        ? { name: "", first: order.first, last: order.last }
        : quick.find((range) => range.name === usual)!,
  );
  const [chosen, remember] = useThen();
  const [meant, setMeant] = useState(order.then);
  const compare = !!order.compare;
  const question = order.question;
  const then = {
    ...chosen,
    then: compare || question ? "notebook" : (meant ?? chosen.then),
  };
  // A question and a comparison have their own way of reading the original.
  const oneFormat = compare || !!question;
  const asksBoth = !oneFormat && then.format === "standard";
  const inProject = then.project || project || projects[0]?.id || "";

  const typed = isDay(when.first) && isDay(when.last);
  const asking = (range = when): Ask => ({
    items: order.items,
    kinds,
    first: range.first,
    last: range.last,
    interval: every,
    one_day: range.name === ONE_DAY,
    days: certain && range.name === certain.name ? certain.runs : [],
    standard: asksBoth,
  });
  const ask = asking();
  const planned = useQuery({
    queryKey: ["order-plan", ask],
    queryFn: () => post<Plan>("/get-data/order", ask),
    enabled: typed,
    placeholderData: keepPreviousData,
  });
  const plan = planned.data;

  // A check belongs to what was asked, so any change puts it away.
  const check = useMutation({
    mutationFn: (body: Ask) => post<Check>("/get-data/order/check", body),
  });
  const mine =
    check.data && JSON.stringify(check.variables) === JSON.stringify(ask)
      ? check.data
      : undefined;
  const polled = useQuery({
    queryKey: ["order-check", mine?.id],
    queryFn: ({ signal }) =>
      api<Check>("/get-data/order/check/" + mine!.id, signal),
    enabled: !!mine,
    initialData: mine,
    refetchInterval: (query) =>
      query.state.data?.state === "running" ? 400 : false,
  });
  const checked = mine && (polled.data ?? mine);
  const stop = useMutation({
    mutationFn: (id: string) => post<Check>(`/get-data/order/check/${id}/stop`),
    onSuccess: (value) => client.setQueryData(["order-check", value.id], value),
  });
  // Leaving the panel ends what it was asking. Nothing else waits for the answer.
  const running = useRef<string>(undefined);
  running.current = checked?.state === "running" ? checked.id : undefined;
  useEffect(
    () => () => {
      if (running.current)
        void post(`/get-data/order/check/${running.current}/stop`);
    },
    [],
  );

  const { jobs, act, refresh } = useDownloads();
  const catalogue = useQuery({
    queryKey: ["get-data"],
    queryFn: ({ signal }) =>
      api<components["schemas"]["GetCatalogue"]>("/get-data", signal),
    staleTime: Infinity,
  });
  const start = useMutation({
    mutationFn: (id: string) =>
      post<Job>("/get-data/order/start", {
        id,
        then: then.then,
        project: then.then === "notebook" ? inProject : null,
        editor: then.editor,
        compare,
        question: question?.id ?? "",
      }),
    onSuccess: refresh,
  });
  const use = useMutation({
    mutationFn: () =>
      post<Opened>("/get-data/order/notebook", {
        ...ask,
        project: inProject,
        editor: then.editor,
        compare,
        question: question?.id ?? "",
      }),
    onSuccess: (made) => {
      void client.invalidateQueries({ queryKey: ["projects"] });
      navigate(
        `/notebooks/${made.project}?show=${encodeURIComponent("notebooks/" + made.notebook)}`,
      );
    },
  });

  function changed() {
    if (running.current) stop.mutate(running.current);
    start.reset();
    use.reset();
    check.reset();
  }
  const pick = (range: typeof when) => {
    changed();
    setWhen(range);
  };

  // A chart needs at least two that have bars.
  const alone =
    compare &&
    !!plan &&
    plan.lines.filter((l) => l.state === "get" || l.state === "here").length <
      2;
  const step =
    planned.isPlaceholderData || alone
      ? "nothing"
      : next(plan, checked, asksBoth);
  const lines =
    checked?.state === "stopped" || start.data ? undefined : checked?.lines;
  const shown = lines ?? plan?.lines ?? [];
  const many = plan?.items.length ?? order.items.length;
  const names = plan?.items.map((item) => item.label) ?? [];
  const converts = oneFormat
    ? []
    : (plan?.lines ?? []).filter((line) => line.standard);
  const only = [...new Set(converts.map((line) => line.only).filter(Boolean))];
  const canMake = converts.some((line) => line.standard === "ready");
  const both = asksBoth && canMake;
  const books = then.then === "notebook" || step === "use";
  const noProject = books && !projects.length;
  const steps = plan?.kinds
    .filter((kind) => kinds.includes(kind.id))
    .flatMap((kind) => kind.intervals ?? []);
  const job = start.data && jobs.find((j) => j.id === start.data.id);
  const asked = checked?.lines.filter((l) => l.state === "get") ?? [];
  const answered = asked.filter((l) => l.size && l.size !== "asking").length;
  const failure =
    planned.error ?? check.error ?? stop.error ?? start.error ?? use.error;

  return (
    <aside className="panel or" aria-labelledby="or-title">
      <header className="between">
        <div>
          <h2 id="or-title" ref={heading} tabIndex={-1}>
            {question
              ? question.ask
              : compare
                ? `Compare ${many}`
                : many > 1
                  ? `Get data for ${many}`
                  : "Get data"}
          </h2>
          <p className="muted">
            {names.slice(0, 5).join(". ")}
            {names.length > 5 && ` and ${names.length - 5} more`}
          </p>
          {question && (
            <p className="muted">
              This is what the question needs. When it is here, the notebook is
              made.
            </p>
          )}
          {compare && (
            <p className="muted">
              Bars of each, and one chart where every price starts at 100.
            </p>
          )}
          {!!hidden && (
            <p className="muted">
              {hidden} of them {hidden === 1 ? "is" : "are"} not on this page
              now.
            </p>
          )}
          {!!plan?.without.length && (
            <p className="muted">No source yet: {plan.without.join(", ")}.</p>
          )}
        </div>
        <button
          type="button"
          className="icon"
          aria-label="Close Get data"
          onClick={close}
        >
          <X />
        </button>
      </header>

      {plan && !plan.kinds.length ? (
        <p>There is no source for this yet.</p>
      ) : (
        <>
          <section role="group" aria-labelledby="or-what">
            <h3 id="or-what">What</h3>
            <div className="or-chips">
              {plan?.kinds
                .filter((kind) =>
                  question
                    ? order.kinds.includes(kind.id)
                    : !compare || kind.id === "bars",
                )
                .map((kind) => (
                  <button
                    key={kind.id}
                    type="button"
                    title={kind.about}
                    disabled={!!question}
                    aria-pressed={kinds.includes(kind.id)}
                    onClick={() => {
                      changed();
                      setKinds(
                        kinds.includes(kind.id)
                          ? kinds.filter((id) => id !== kind.id)
                          : [...kinds, kind.id],
                      );
                    }}
                  >
                    {kind.name}
                  </button>
                ))}
            </div>
            {!!steps?.length && (
              <label className="or-every">
                One bar every
                <select
                  value={every}
                  disabled={!!question}
                  onChange={(e) => {
                    changed();
                    setEvery(e.target.value as Interval);
                  }}
                >
                  {[...new Set([...steps, every])].map((value) => (
                    <option key={value}>{value}</option>
                  ))}
                </select>
              </label>
            )}
          </section>

          <section role="group" aria-labelledby="or-when">
            <h3 id="or-when">When</h3>
            <div className="or-chips">
              {certain && (
                <button
                  type="button"
                  aria-pressed={when.name === certain.name}
                  onClick={() =>
                    pick({ ...between(certain.runs), name: certain.name })
                  }
                >
                  {certain.name}
                </button>
              )}
              {quick.map((range) => (
                <button
                  key={range.name}
                  type="button"
                  aria-pressed={when.name === range.name}
                  onClick={() => pick(range)}
                >
                  {range.name}
                </button>
              ))}
            </div>
            <div className="or-dates">
              <input
                type="date"
                aria-label="First day"
                value={when.first}
                max={plan?.last}
                onChange={(e) =>
                  pick({ ...when, name: "", first: e.target.value })
                }
              />
              <span>to</span>
              <input
                type="date"
                aria-label="Last day"
                value={when.last}
                max={plan?.last}
                onChange={(e) =>
                  pick({ ...when, name: "", last: e.target.value })
                }
              />
            </div>
            <p className={plan?.problem ? "or-warn" : "muted"} role="status">
              {!typed
                ? "Choose both dates."
                : plan?.problem ||
                  (when.name === ONE_DAY
                    ? "The newest complete day there is"
                    : certain && when.name === certain.name
                      ? manyDates(certain.runs)
                      : plan &&
                        `${plan.days.toLocaleString("en-GB")} ${plan.days === 1 ? "day" : "days"}, whole days in UTC`)}
            </p>
          </section>

          {!!converts.length && (
            <section role="group" aria-labelledby="or-format">
              <h3 id="or-format">Format</h3>
              {canMake ? (
                <>
                  <div className="or-chips">
                    {(Object.keys(formatNames) as Format[]).map((value) => (
                      <button
                        key={value}
                        type="button"
                        aria-pressed={asksBoth === (value === "standard")}
                        onClick={() => {
                          changed();
                          remember({ format: value });
                        }}
                      >
                        {formatNames[value]}
                      </button>
                    ))}
                  </div>
                  <p className="muted">
                    {both
                      ? `The same columns for every source, for trading programs. The original is kept. ${only.length === 1 ? `Only it has ${only[0]}.` : "It also has values that the Standard format does not."}`
                      : "The source’s own files, unchanged."}
                  </p>
                </>
              ) : (
                <NeedsProgram />
              )}
            </section>
          )}

          <section aria-labelledby="or-lines">
            <h3 id="or-lines">You will get</h3>
            {shown.length > FEW ? (
              <ul className="or-lines">
                {totals(shown).map((group) => (
                  <li key={group.kind}>
                    <details>
                      <summary>
                        <span>
                          <strong>{group.name}</strong>
                          <small className="muted">{group.text}</small>
                        </span>
                        <span>{group.size}</span>
                      </summary>
                      <ul className="or-lines">
                        {group.lines.map((line) => (
                          <One
                            key={line.item}
                            line={line}
                            go={navigate}
                            made={both ? standardOf(line, !!lines) : ""}
                          />
                        ))}
                      </ul>
                    </details>
                  </li>
                ))}
              </ul>
            ) : (
              <ul className="or-lines">
                {shown.map((line) => (
                  <One
                    key={line.item + line.kind}
                    line={line}
                    kind
                    made={
                      both ? standardOf(line, checked?.state === "done") : ""
                    }
                    go={navigate}
                  />
                ))}
              </ul>
            )}
            {!start.data &&
              (checked?.state === "done" ? checked : plan)?.inside?.map(
                (each, i, all) => (
                  <WhatsInside
                    key={each.kind + each.source_name + i}
                    title={
                      all.length > 1
                        ? `What’s inside: ${each.name.toLowerCase()} from ${each.source_name}`
                        : "What’s inside"
                    }
                    told={each}
                    step={every}
                    compare={compare}
                  />
                ),
              )}
            {alone && (
              <p className="or-warn">
                At least two of them need bars of this size.
              </p>
            )}
            {!!plan && !plan.problem && !alone && !start.data && (
              <div className="or-note" role="status">
                <Note
                  plan={plan}
                  check={checked}
                  chosen={!!shown.length}
                  step={step}
                />
                {checked?.state === "done" &&
                  isMuch(plan, checked) &&
                  when.name !== ONE_DAY && (
                    <button
                      type="button"
                      onClick={() => {
                        const day = quick[0];
                        pick(day);
                        check.mutate(asking(day));
                      }}
                    >
                      Try one day first
                    </button>
                  )}
              </div>
            )}
          </section>

          <section role="group" aria-labelledby="or-then">
            <h3 id="or-then">Then</h3>
            {step !== "use" && !compare && !question && (
              <div className="or-chips">
                {(
                  [
                    ["notebook", "Open a notebook"],
                    ["download", "Just download"],
                  ] as const
                ).map(([value, label]) => (
                  <button
                    key={value}
                    type="button"
                    aria-pressed={then.then === value}
                    onClick={() => {
                      setMeant(undefined);
                      remember({ then: value });
                    }}
                  >
                    {label}
                  </button>
                ))}
              </div>
            )}
            {books &&
              (projects.length ? (
                <div className="or-dates">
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
                    value={then.editor}
                    onChange={(e) =>
                      remember({ editor: e.target.value as typeof then.editor })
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
            {books && canMake && (
              <p className="muted">
                The notebook reads the {both ? "Standard format" : "Original"}.
              </p>
            )}
          </section>

          {start.data ? (
            <div className="or-done">
              <p role="status">
                Started. You can keep working.{" "}
                {start.data.then === "notebook"
                  ? "The notebook is made when the data is here."
                  : "You will find it in My data."}
              </p>
              {job && (
                <ul className="gd-jobs">
                  <Download
                    job={job}
                    kinds={catalogue.data?.kinds ?? []}
                    act={(path) => act.mutate(job.id + "/" + path)}
                    navigate={navigate}
                  />
                </ul>
              )}
            </div>
          ) : (
            <div className="or-go">
              <button
                type="button"
                className="primary"
                disabled={
                  step === "nothing" ||
                  step === "wait" ||
                  check.isPending ||
                  start.isPending ||
                  use.isPending ||
                  ((step === "get" || step === "use") && noProject)
                }
                onClick={() =>
                  step === "use"
                    ? use.mutate()
                    : step === "get"
                      ? start.mutate(checked!.id)
                      : check.mutate(ask)
                }
              >
                {step === "use"
                  ? "Use it in a notebook"
                  : step === "check"
                    ? "Check the size"
                    : step === "wait"
                      ? `Asking, ${answered} of ${asked.length}`
                      : step === "get"
                        ? getLabel(checked!)
                        : checked && !checked.fits
                          ? "It does not fit"
                          : checked
                            ? "Nothing to get"
                            : "Get data"}
              </button>
              {step === "wait" && (
                <button type="button" onClick={() => stop.mutate(checked!.id)}>
                  Stop asking
                </button>
              )}
            </div>
          )}
          {failure && <p role="alert">{failure.message}</p>}
          {plan && (
            <p>
              <a
                href={plan.more}
                onClick={(e) => {
                  e.preventDefault();
                  navigate(plan.more);
                }}
              >
                More choices
              </a>
            </p>
          )}
        </>
      )}
    </aside>
  );
}

function One({
  line,
  kind,
  made,
  go,
}: {
  line: Line;
  kind?: boolean;
  /** What its Standard format means. */
  made: string;
  go: (path: string) => void;
}) {
  const label = kind ? `${line.label}, ${line.name.toLowerCase()}` : line.label;
  return (
    <li aria-label={`${label}: ${daysOf(line)}`}>
      <span>
        <strong>{label}</strong>
        <small className={line.here ? "or-have" : "muted"}>
          {daysOf(line)}
        </small>
        {made && <small className="muted">{made}</small>}
        {line.note && <small className="muted">{line.note}</small>}
      </span>
      {line.state === "key" ? (
        <button type="button" onClick={() => go("/data-sources/alpaca")}>
          Add your key
        </button>
      ) : (
        <span className={size(line) === "✓" ? "or-have" : undefined}>
          {size(line)}
        </span>
      )}
    </li>
  );
}

/** One sentence: what to do next, or how it compares with the free space. */
function Note({
  plan,
  check,
  chosen,
  step,
}: {
  plan: Plan;
  check?: Check;
  chosen: boolean;
  step: ReturnType<typeof next>;
}) {
  const free = bytes(check?.free ?? plan.free);
  if (!chosen) return <p className="muted">Choose what you want.</p>;
  if (step === "use")
    return <p className="muted">Nothing to download. You can use it now.</p>;
  if (check?.state === "stopped")
    return <p className="muted">Stopped. Nothing was downloaded.</p>;
  if (!check || check.state === "running")
    return (
      <p className="muted">
        {check
          ? "Only the size is asked for. Nothing is downloaded."
          : step === "nothing"
            ? ""
            : "Studio asks the sources for the size only when you click."}
      </p>
    );
  if (!check.fits)
    return (
      <p className="or-warn">
        This does not fit. You have {free} free, and Studio leaves{" "}
        {bytes(plan.reserve)} of it alone.
      </p>
    );
  if (isMuch(plan, check))
    return (
      <p className="or-warn">
        This is a lot. You have {free} free. Try one day first?
      </p>
    );
  const more = check.standard_bytes ?? 0;
  return (
    <p className="muted">
      {more > 0 &&
        `The Standard format needs ${more < 1e6 ? "" : "about "}${bytes(more)} more, by our estimate. `}
      You have {free} free.
    </p>
  );
}
