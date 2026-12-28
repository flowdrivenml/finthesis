/** Add data: a file of your own becomes Trades or Depth data. */
import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post, type Workspace } from "./api";
import { ErrorNotice } from "./OperationControls";
import {
  formatSize,
  marketKinds,
  needsRecords,
  previewRow,
  refusal,
  utcText,
  type Answers,
  type FileRef,
  type Folders,
  type Inspection,
  type MarketKind,
  type Problem,
  type SymbolSummary,
} from "./addData";
import DukascopyNotes from "./DukascopyNotes";
import DropFile, { Choice, type Origin } from "./AddDataFile";
import Columns from "./AddDataColumns";
import CheckStep from "./AddDataCheck";
import Market, {
  draft,
  instrumentReady,
  rulesReady,
  type Draft,
  type Known,
} from "./AddDataMarket";
import "./Operations.css";
import "./AddData.css";

type Job = {
  id: string;
  status: "running" | "complete" | "failed";
  step: string;
  steps: string[];
  message: string | null;
  datasets: string[];
};
type Catalogue = { exchanges: Record<string, string>; instruments: string[] };
type Traded = "Stock" | "Crypto" | "Future" | "Option";

const steps = ["File", "Market details", "Columns", "Check and add"];
const stepNames: Record<string, string> = {
  clean: "Read and check every row",
  exchange: "Save the exchange",
  instrument: "Save the instrument",
  rules: "Save the rules",
  layout: "Save the file layout",
  register: "Register the data",
  normalize: "Convert to Datasets",
};
/** Before the file can be read there is still one instrument to describe. */
const unread: SymbolSummary = {
  symbol: "",
  rows: 0,
  events: 0,
  first_ns: null,
  last_ns: null,
  total_size: "0",
  buys: 0,
  sells: 0,
  duplicate_trade_ids: 0,
  time_goes_backwards: 0,
  gap_count: 0,
  gaps: [],
  head: [],
  tail: [],
};

/** XMLHttpRequest streams the file from disk and reports progress. */
function upload(file: File, progress: (share: number) => void) {
  return new Promise<FileRef>((done, fail) => {
    const request = new XMLHttpRequest();
    request.open(
      "POST",
      "/api/v1/add/upload?name=" + encodeURIComponent(file.name),
    );
    request.setRequestHeader("X-FinThesis", "studio");
    request.setRequestHeader("Content-Type", "application/octet-stream");
    request.upload.onprogress = (e) => progress(e.loaded / (e.total || 1));
    request.onload = () => {
      const body = JSON.parse(request.responseText || "null");
      if (request.status === 200) done({ upload: body.upload });
      else fail(new Error(body?.detail ?? "The upload failed."));
    };
    request.onerror = () => fail(new Error("The upload failed."));
    request.send(file);
  });
}

export default function AddData({ navigate }: Workspace) {
  const cache = useQueryClient();
  const [step, setStep] = useState(0);
  const [file, setFile] = useState<FileRef | null>(null);
  const [fileName, setFileName] = useState("");
  const [share, setShare] = useState<number | null>(null);
  const [folder, setFolder] = useState("inbox");
  const [data, setData] = useState<"" | "trades" | "depth">("");
  const [traded, setTraded] = useState<Traded | "">("");
  const [kind, setKind] = useState<MarketKind | "">("");
  const [origin, setOrigin] = useState<Origin>({
    who: "",
    provider: "",
    product: "",
  });
  const [exchange, setExchange] = useState({ code: "", name: "" });
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [known, setKnown] = useState<Record<string, Known>>({});
  const [inspection, setInspection] = useState<Inspection | null>(null);
  const [refused, setRefused] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [job, setJob] = useState<string | null>(null);
  const latest = useRef(0);

  const folders = useQuery({
    queryKey: ["add-folders", folder],
    queryFn: ({ signal }) =>
      api<Folders>("/add/folders?folder=" + folder, signal),
  });
  const catalogue = useQuery({
    queryKey: ["add-known"],
    queryFn: ({ signal }) => api<Catalogue>("/add/known", signal),
  });

  const inspect = useMutation({
    mutationFn: async (input: {
      file: FileRef;
      data?: string;
      answers?: Answers;
      ticket: number;
    }) => ({
      ticket: input.ticket,
      result: await post<Inspection | { problem: Problem }>("/add/inspect", {
        file: input.file,
        data: input.data || null,
        answers: input.answers ?? null,
      }),
    }),
    onSuccess: async ({ ticket, result }) => {
      // A later choice replaces an earlier, slower answer.
      if (ticket !== latest.current) return;
      if (!("answers" in result)) {
        setInspection(null);
        setRefused(refusal(result.problem));
        return;
      }
      setRefused("");
      setInspection(result);
      setData(result.answers.data);
      setConfirmed(false);
      const saved = result.remembered;
      if (saved?.source && !origin.who) {
        const own = ["Databento", "My own recording"].includes(
          saved.source.provider,
        );
        setOrigin({
          who: own
            ? (saved.source.provider as Origin["who"])
            : "Another provider",
          provider: own ? "" : saved.source.provider,
          product: saved.source.product,
        });
      }
      if (saved?.exchange && !exchange.code) setExchange(saved.exchange);
      const found = result.measured?.symbols.length
        ? result.measured.symbols
        : [unread];
      const names = await post<string[]>(
        "/add/symbols",
        found.map((s) => s.symbol),
      );
      setDrafts((before) =>
        Object.fromEntries(
          found.map((s, i) => {
            const fresh = draft(s, names[i] ?? "");
            const old = before[s.symbol];
            return [
              s.symbol,
              old
                ? {
                    ...old,
                    from: old.from || fresh.from,
                    to: old.to || fresh.to,
                  }
                : fresh,
            ];
          }),
        ),
      );
    },
  });

  function read(next: FileRef, options: { data?: string; answers?: Answers }) {
    latest.current += 1;
    inspect.mutate({ file: next, ...options, ticket: latest.current });
  }
  function change(answers: Answers) {
    if (!inspection || !file) return;
    setInspection({ ...inspection, answers });
    read(file, { answers });
  }
  function reset() {
    setFile(null);
    setFileName("");
    setInspection(null);
    setDrafts({});
    setKnown({});
    setJob(null);
    setRefused("");
    setData("");
    setStep(0);
    run.reset();
  }
  function start(next: FileRef, name: string) {
    reset();
    setFile(next);
    setFileName(name);
    read(next, {});
  }
  async function choose(chosen: File) {
    setShare(0);
    setRefused("");
    try {
      start(await upload(chosen, setShare), chosen.name);
    } catch (error) {
      setRefused((error as Error).message);
    }
    setShare(null);
  }

  const market = kind ? marketKinds[kind] : null;
  const symbols = inspection
    ? inspection.measured?.symbols.length
      ? inspection.measured.symbols
      : [unread]
    : [];
  const chosen = symbols.filter((s) => drafts[s.symbol]?.include);
  const source = {
    provider:
      origin.who === "Another provider" ? origin.provider.trim() : origin.who,
    product: origin.product.trim(),
    origin:
      origin.who === "My own recording"
        ? "My own recording"
        : "Received from " +
          (origin.who === "Another provider" ? origin.provider : origin.who),
  };
  const sourceReady = !!(source.provider && source.product);
  const exchangeReady = !!(exchange.code && exchange.name);
  const exchangeFound = !!catalogue.data?.exchanges[exchange.code];
  const all = (test: (d: Draft, k?: Known) => boolean) =>
    chosen.length > 0 &&
    chosen.every((s) => test(drafts[s.symbol], known[s.symbol]));
  const readable =
    !!inspection &&
    !needsRecords(inspection) &&
    !!inspection.measured?.symbols.some((s) => s.rows);
  const clean =
    readable &&
    (!inspection!.problem || inspection!.answers.skip_bad_rows === true);
  const mustConfirm = inspection?.suggestions.some((s) => s.confirm);
  const complete = [
    !!inspection && !!market && sourceReady,
    !!market && exchangeReady && all(instrumentReady) && all(rulesReady),
    readable,
    clean && (!mustConfirm || confirmed) && !inspect.isPending,
  ];
  const hints = [
    "Choose a file, what is traded and where it came from",
    "Fill in the market details",
    "Choose what each column means",
    "Check the rows above",
  ];

  function request() {
    return {
      answers: { ...inspection!.answers },
      signature: inspection!.signature,
      source,
      exchange,
      markets: chosen.map((s) => {
        const d = drafts[s.symbol];
        const existing = known[s.symbol];
        const next = new Date((d.to || d.from) + "T00:00:00Z");
        next.setUTCDate(next.getUTCDate() + 1);
        return {
          file_symbol: s.symbol,
          instrument: {
            instrument_type: market!.instrument,
            market_category: market!.market,
            symbol: d.symbol,
            base_asset: existing?.instrument ? null : d.base,
            quote_asset: existing?.instrument ? null : d.quote,
          },
          rules: existing?.rules
            ? null
            : {
                quantity_type: d.quantity,
                tick_size: d.tick,
                qty_step: d.step,
                contract_value:
                  d.quantity === "contracts" ? d.contractValue : null,
                contract_value_asset:
                  d.quantity === "contracts" ? d.contractAsset : null,
                valid_from: d.from + "T00:00:00Z",
                valid_to: next.toISOString().slice(0, 19) + "Z",
                provenance: d.checkedAt.trim(),
              },
        };
      }),
    };
  }

  const run = useMutation({
    mutationFn: () => post<Job>("/add/run", { file, request: request() }),
    onSuccess: (started) => setJob(started.id),
  });
  const progress = useQuery({
    queryKey: ["add-job", job],
    enabled: !!job,
    queryFn: ({ signal }) => api<Job>("/add/jobs/" + job, signal),
    refetchInterval: (query) =>
      query.state.data && query.state.data.status !== "running" ? false : 500,
  });
  const current = job ? progress.data : undefined;
  const running =
    run.isPending || (!!job && (!current || current.status === "running"));
  const done = current?.status === "complete";
  useEffect(() => {
    if (!current || current.status === "running") return;
    cache.invalidateQueries({ queryKey: ["add-known"] });
    cache.invalidateQueries({ queryKey: ["datasets"] });
    if (current.status === "complete")
      cache.invalidateQueries({ queryKey: ["add-market"] });
  }, [current?.status]);

  const toml = useQuery({
    queryKey: ["add-toml", inspection?.answers_toml, source, exchange, drafts],
    enabled: step === 3 && complete[0] && complete[1],
    queryFn: () => post<string>("/add/toml", request()),
    retry: false,
  });

  /** To do, New, Ready, Saved or Found, with a short description. */
  const state = (
    ready: boolean,
    found: boolean,
    fresh: "New" | "Ready" | "Found" = "New",
  ) => (done ? "Saved" : found ? "Found" : ready ? fresh : "To do");
  const drafted = chosen.map((s) => drafts[s.symbol]);
  const first = chosen.find((s) => s.first_ns)?.first_ns;
  const columns = inspection?.answers.columns;
  const panel: [string, string, string][] = [
    ["Exchange", state(exchangeReady, exchangeFound), exchange.name],
    [
      "Instrument",
      state(
        !!market && all(instrumentReady),
        all((_, k) => !!k?.instrument),
      ),
      drafted.map((d) => d.symbol).join(", "),
    ],
    [
      "Rules",
      state(
        !!market && all(rulesReady),
        all((_, k) => !!k?.rules),
      ),
      drafted[0]?.tick ? "Price step " + drafted[0].tick : "",
    ],
    [
      "File layout",
      state(readable, !!inspection?.remembered, "Ready"),
      columns
        ? [
            columns.time.length && "time",
            (columns.price || columns.bids || columns.bid_price) && "price",
            (columns.size || columns.bids || columns.bid_size) && "size",
            columns.side && "side",
          ]
            .filter(Boolean)
            .join(", ")
        : "",
    ],
    [
      "Source",
      state(sourceReady, false, "Ready"),
      [source.provider, source.product].filter(Boolean).join(", "),
    ],
    [
      "Period",
      state(!!first, false, "Found"),
      first ? utcText(first).slice(0, 10) : "",
    ],
  ];

  const kindsFor = (group: Traded) =>
    Object.entries(marketKinds).filter(([, m]) => m.group === group);

  return (
    <div className="op-workspace">
      <h1>Add data</h1>
      {new URLSearchParams(location.search).get("from") === "dukascopy" && (
        <DukascopyNotes />
      )}
      <nav className="add-tabs" aria-label="Steps">
        {steps.map((name, i) => (
          <button
            key={name}
            type="button"
            aria-current={step === i ? "step" : undefined}
            data-done={complete[i] && i < step}
            disabled={i > 0 && !complete.slice(0, i).every(Boolean)}
            onClick={() => setStep(i)}
          >
            {i + 1}. {name}
          </button>
        ))}
      </nav>
      <div className="add-layout">
        <div>
          {step === 0 && (
            <>
              <DropFile
                fileName={fileName}
                found={
                  inspection
                    ? inspection.layers
                        .map((l, i) =>
                          i === inspection.layers.length - 1 &&
                          inspection.json === "lines"
                            ? "JSONL"
                            : l.toUpperCase(),
                        )
                        .join(" → ") +
                      " · " +
                      formatSize(inspection.size)
                    : refused
                      ? "This file was not accepted"
                      : ""
                }
                busy={running}
                share={share}
                folders={folders.data}
                folder={folder}
                setFolder={setFolder}
                choose={choose}
                pick={start}
              />
              {refused && (
                <p className="op-warning" role="alert">
                  {refused}
                </p>
              )}
              <ErrorNotice error={inspect.error || folders.error} />
              <section className="panel pad stack">
                <Choice
                  label="What does it contain?"
                  value={data}
                  options={[
                    ["trades", "Trades"],
                    ["depth", "Depth"],
                  ]}
                  change={(next) => {
                    setData(next);
                    if (file) read(file, { data: next });
                  }}
                />
                <Choice<Traded>
                  label="What is traded?"
                  value={traded}
                  options={[
                    ["Stock", "Stock"],
                    ["Crypto", "Crypto"],
                    ["Future", "Future"],
                    ["Option", "Option"],
                  ]}
                  change={(next) => {
                    setTraded(next);
                    setKind(kindsFor(next)[0][0] as MarketKind);
                    setKnown({});
                  }}
                />
                {traded === "Crypto" && (
                  <label className="add-field">
                    Which kind of crypto market?
                    <select
                      value={kind}
                      onChange={(e) => setKind(e.target.value as MarketKind)}
                    >
                      {kindsFor("Crypto").map(([key, m]) => (
                        <option key={key} value={key}>
                          {m.label}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                <Choice<Exclude<Origin["who"], "">>
                  label="Where did you get it?"
                  value={origin.who}
                  options={[
                    ["Databento", "Databento"],
                    ["My own recording", "My own recording"],
                    ["Another provider", "Another provider"],
                  ]}
                  change={(who) => setOrigin({ ...origin, who })}
                />
                {origin.who === "Another provider" && (
                  <label className="add-field">
                    Name of the provider
                    <input
                      value={origin.provider}
                      onChange={(e) =>
                        setOrigin({ ...origin, provider: e.target.value })
                      }
                    />
                  </label>
                )}
                <label className="add-field">
                  Product or description
                  <input
                    value={origin.product}
                    placeholder="Trade history export"
                    onChange={(e) =>
                      setOrigin({ ...origin, product: e.target.value })
                    }
                  />
                  <small className="muted">
                    Written into the record, so you can trace it later
                  </small>
                </label>
              </section>
              <p className="muted">
                Your file is never changed, and nothing appears in Datasets
                until every step passes.{" "}
                <a
                  href="/workflows?family=import"
                  onClick={(e) => {
                    e.preventDefault();
                    navigate("/workflows?family=import");
                  }}
                >
                  Only store a copy, without converting it
                </a>
              </p>
            </>
          )}

          {step === 1 && market && inspection && (
            <section className="panel pad">
              <div className="add-grid">
                <label>
                  Exchange code
                  <input
                    list="add-exchanges"
                    value={exchange.code}
                    placeholder="nasdaq"
                    onChange={(e) => {
                      const code = e.target.value
                        .toLowerCase()
                        .replace(/[^a-z0-9_]/g, "_");
                      setExchange({
                        code,
                        name: catalogue.data?.exchanges[code] ?? exchange.name,
                      });
                      setKnown({});
                    }}
                  />
                  <datalist id="add-exchanges">
                    {Object.entries(catalogue.data?.exchanges ?? {}).map(
                      ([code, name]) => (
                        <option key={code} value={code}>
                          {name}
                        </option>
                      ),
                    )}
                  </datalist>
                </label>
                <label>
                  Exchange name
                  <input
                    value={exchange.name}
                    placeholder="Nasdaq"
                    readOnly={exchangeFound}
                    onChange={(e) =>
                      setExchange({ ...exchange, name: e.target.value })
                    }
                  />
                </label>
              </div>
              {exchangeFound && all((_, k) => !!k?.instrument && !!k.rules) && (
                <p className="add-found">Nothing to fill in.</p>
              )}
              {symbols.map(
                (summary) =>
                  drafts[summary.symbol] && (
                    <Market
                      key={summary.symbol}
                      exchange={exchange.code}
                      kind={market}
                      summary={summary}
                      several={symbols.length > 1}
                      prices={summary.head.map(
                        (line) =>
                          previewRow(line, inspection.answers.data).price.split(
                            " ",
                          )[0],
                      )}
                      sizes={summary.head.map((line) =>
                        previewRow(line, inspection.answers.data)
                          .size.split(" ")
                          .at(inspection.answers.data === "depth" ? -1 : 0)!,
                      )}
                      value={drafts[summary.symbol]}
                      change={(next) =>
                        setDrafts({ ...drafts, [summary.symbol]: next })
                      }
                      found={(next) =>
                        setKnown((before) => ({
                          ...before,
                          [summary.symbol]: next,
                        }))
                      }
                    />
                  ),
              )}
            </section>
          )}

          {step === 2 && inspection && (
            <>
              {inspection.problem && (
                <p className="op-warning" role="alert">
                  {refusal(inspection.problem)}
                </p>
              )}
              <Columns inspection={inspection} change={change} />
              <ErrorNotice error={inspect.error} />
            </>
          )}

          {step === 3 && inspection && (
            <>
              <CheckStep
                inspection={inspection}
                symbols={chosen}
                market={(symbol) =>
                  exchange.code + " " + (drafts[symbol]?.symbol ?? symbol)
                }
                change={change}
                confirmed={confirmed}
                confirm={setConfirmed}
              />
              {current && (
                <ol className="add-steps" aria-label="Progress">
                  {current.steps.map((name, i) => {
                    const now = current.steps.indexOf(current.step);
                    const at =
                      done || i < now
                        ? "done"
                        : i > now
                          ? "waiting"
                          : current.status === "failed"
                            ? "failed"
                            : "now";
                    return (
                      <li key={name} data-state={at}>
                        {stepNames[name] ?? name}
                        {at === "done" && " · done"}
                        {at === "now" && " · working…"}
                        {at === "failed" && " · failed"}
                      </li>
                    );
                  })}
                </ol>
              )}
              {current?.status === "failed" && (
                <p className="op-warning" role="alert">
                  {stepNames[current.step] ?? current.step} failed:{" "}
                  {current.message} Your answers are kept. Fix the problem and
                  try again.
                </p>
              )}
              <ErrorNotice error={run.error || progress.error} />
              {done && (
                <p className="add-found" role="status">
                  Added to Datasets.
                </p>
              )}
              <details>
                <summary>Advanced</summary>
                <p className="muted">Everything that will be saved, as TOML.</p>
                <pre className="add-code">
                  {toml.data ?? inspection.answers_toml}
                </pre>
              </details>
            </>
          )}

          <div className="add-actions">
            {!complete[step] && !done && (
              <span className="add-hint">{hints[step]}</span>
            )}
            {step > 0 && !done && (
              <button disabled={running} onClick={() => setStep(step - 1)}>
                Back
              </button>
            )}
            {step < 3 && (
              <button
                className="primary"
                disabled={!complete[step]}
                onClick={() => setStep(step + 1)}
              >
                Continue
              </button>
            )}
            {step === 3 && !done && (
              <button
                className="primary"
                disabled={!complete.every(Boolean) || running}
                onClick={() => {
                  setJob(null);
                  run.mutate();
                }}
              >
                Add to Datasets
              </button>
            )}
            {done && <button onClick={reset}>Add another file</button>}
            {done &&
              current.datasets.map((key, i) => (
                <button
                  key={key}
                  className="primary"
                  onClick={() =>
                    navigate(
                      "/datasets/Normalized/" +
                        encodeURIComponent(key) +
                        "?notebook=1",
                    )
                  }
                >
                  Open {drafts[chosen[i]?.symbol]?.symbol} in a notebook
                </button>
              ))}
          </div>
        </div>
        <aside className="panel pad" aria-label="What will be registered">
          <h2>What will be registered</h2>
          {panel.map(([name, value, detail]) => (
            <div key={name} className="add-item">
              <strong>{name}</strong>
              <span data-state={value}>{value}</span>
              <small>{detail}</small>
            </div>
          ))}
        </aside>
      </div>
    </div>
  );
}
