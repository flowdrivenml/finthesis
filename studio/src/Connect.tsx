/** Connect: everything that needs a key or an account, on one page. Nothing is
 * sent anywhere until a button is pressed, and the clipboard is read only by
 * "Paste and connect". */
import { useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post, type Workspace } from "./api";
import { backTo, firstStep, pageName, strongPassword } from "./connect";
import type { components } from "./schema";
import { RulesText } from "./SourceRules";
import RemoveKey from "./RemoveKey";
import "./Connect.css";

type Schema = components["schemas"];
type Source = Schema["ConnectSource"];
type State = Schema["ConnectPage"];

const COUNTS = [
  "No",
  "One",
  "Two",
  "Three",
  "Four",
  "Five",
  "Six",
  "Seven",
  "Eight",
  "Nine",
  "Ten",
];
const written = (value: string) =>
  new Date(value + "T00:00:00Z").toLocaleDateString("en-GB", {
    day: "numeric",
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  });

export default function Connect({ navigate }: Workspace) {
  const params = new URLSearchParams(location.search);
  const state = useQuery({
    queryKey: ["connect"],
    queryFn: ({ signal }) => api<State>("/connect", signal),
    refetchOnWindowFocus: false,
  });
  if (state.error)
    return (
      <p role="alert" className="panel pad">
        {state.error.message}
      </p>
    );
  if (!state.data) return <p role="status">Opening…</p>;
  const { sources, free } = state.data;
  const chosen =
    sources.find((s) => s.id === params.get("source")) ?? sources[0]!;
  const back = backTo(params.get("back"));
  return (
    <div className="stack cn">
      <div>
        <h1>Connect</h1>
        <p className="muted cn-lead">
          {COUNTS[free] ?? free} crypto sources already work without a key.
          These need one, or can use one.
        </p>
      </div>
      <div className="cn-columns">
        <nav className="panel cn-list" aria-label="Sources">
          {sources.map((s) => (
            <button
              key={s.id}
              type="button"
              aria-pressed={s.id === chosen.id}
              onClick={() => {
                const next = new URLSearchParams(location.search);
                next.set("source", s.id);
                navigate("/connect?" + next.toString());
              }}
            >
              <span>
                <strong>{s.name}</strong>
                <small className="muted">{s.gives}</small>
              </span>
              <span
                className={
                  !s.connected && s.tag === "Optional" ? "muted" : "cn-tag"
                }
              >
                {s.connected ? "Connected" : s.tag}
              </span>
            </button>
          ))}
        </nav>
        <Steps
          key={chosen.id}
          source={chosen}
          page={state.data}
          back={back}
          navigate={navigate}
        />
      </div>
    </div>
  );
}

function Step({
  number,
  title,
  text,
  children,
}: {
  number: number;
  title: string;
  text: string;
  children: ReactNode;
}) {
  return (
    <li>
      <div>
        <h3>
          {number}. {title}
        </h3>
        <p className="muted">{text}</p>
      </div>
      {children}
    </li>
  );
}

function Steps({
  source,
  page,
  back,
  navigate,
}: {
  source: Source;
  page: State;
  back: string;
  navigate: (path: string) => void;
}) {
  const client = useQueryClient();
  const [step, setStep] = useState(source.part ? 3 : 1);
  // Shown only when the browser does not let Studio read the clipboard.
  const [field, setField] = useState(false);
  const [typed, setTyped] = useState("");
  const [said, setSaid] = useState("");
  const [pasted, setPasted] = useState(false);
  const [password, setPassword] = useState<{ text: string; copied: boolean }>();
  const refresh = (next: Source) => {
    client.setQueryData<State>(["connect"], (old) =>
      old
        ? {
            ...old,
            sources: old.sources.map((s) => (s.id === next.id ? next : s)),
          }
        : old,
    );
    // The rest of Studio catches up without holding the button.
    void client.invalidateQueries();
  };
  const connect = useMutation({
    mutationFn: (text: string) =>
      post<Source>("/connect/" + source.id, { text }),
    onSuccess: refresh,
    onSettled: () => setTyped(""),
  });
  const remove = useMutation({
    mutationFn: () => post<Source>(`/connect/${source.id}/remove`),
    onSuccess: (next) => {
      setStep(1);
      setPasted(false);
      return refresh(next);
    },
  });
  const accept = useMutation({
    mutationFn: () =>
      post(`/get-data/more/${source.id}/rules`, {
        version: source.rules!.version,
      }),
    onSuccess: () => client.invalidateQueries(),
  });

  const paste = async () => {
    setSaid("");
    connect.reset();
    let text: string;
    try {
      text = await navigator.clipboard.readText();
    } catch {
      setField(true);
      return;
    }
    if (!text.trim()) {
      setSaid("Your clipboard is empty. Copy the key first.");
      return;
    }
    setPasted(true);
    connect.mutate(text);
  };
  const suggest = async () => {
    const text = strongPassword();
    let copied = true;
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      copied = false;
    }
    setPassword({ text, copied });
  };
  const clear = async () => {
    try {
      await navigator.clipboard.writeText("");
      setPasted(false);
      setSaid("The clipboard is empty now.");
    } catch {
      setSaid("The browser did not let Studio clear it. Copy something else.");
    }
  };
  const hot = (n: number) => (step === n ? "button primary" : "button");
  const unread = !!source.rules && !source.accepted;
  const first = firstStep(source.id);
  const failed = connect.error ?? remove.error ?? accept.error;
  const rules = unread && (
    <section className="cn-rules ms-rules" aria-label="Rules">
      <RulesText rules={source.rules!} />
      <label className="row">
        <input
          type="checkbox"
          checked={accept.isPending}
          onChange={() => accept.mutate()}
        />
        {source.rules!.agree}
      </label>
    </section>
  );

  return (
    <section className="panel cn-steps" aria-label="Steps">
      <div>
        <h2>{source.name}</h2>
        <p className="cn-good">{source.good}</p>
        <p className={source.warn ? "cn-warn" : "muted"}>{source.need}</p>
        {source.offer && (
          <p className="muted">
            As of {written(page.checked)}.{" "}
            <a href={source.offer} target="_blank" rel="noreferrer">
              Their prices
            </a>
            {source.limit && (
              <>
                {" · "}
                <a href={source.limit} target="_blank" rel="noreferrer">
                  Set a monthly limit there first
                </a>
              </>
            )}
          </p>
        )}
        {source.about && <p className="muted">{source.about}</p>}
        {source.research && !source.connected && (
          <p>
            <strong>{source.research}</strong>
          </p>
        )}
        {source.id === "alpaca" && (
          <p className="muted">
            <strong>Works with Alpaca.</strong> Thank you to Alpaca for market
            data that people can use in their own research.{" "}
            <a href="https://alpaca.markets" target="_blank" rel="noreferrer">
              alpaca.markets
            </a>
          </p>
        )}
      </div>

      {failed && <p role="alert">{failed.message}</p>}
      {said && <p role="status">{said}</p>}
      {source.part && !source.connected && <p role="status">{source.part}</p>}
      {source.refused && (
        <RemoveKey busy={remove.isPending} remove={() => remove.mutate()} />
      )}

      {source.connected ? (
        <div className="cn-done">
          <h3>Connected</h3>
          {!source.kept && <p>The key is forgotten when Studio closes.</p>}
          {source.openbb && (
            <p>
              The key is in OpenBB’s settings file, not in the password store.
            </p>
          )}
          <div className="row">
            {back && (
              <button
                type="button"
                className="primary"
                onClick={() => navigate(back)}
              >
                Back to {pageName(back)}
              </button>
            )}
            {first && (
              <button
                type="button"
                className={back ? undefined : "primary"}
                onClick={() => navigate(first.path)}
              >
                {first.label}
              </button>
            )}
            {pasted && (
              <button type="button" onClick={() => void clear()}>
                Clear the clipboard
              </button>
            )}
            {!source.rules_only && (
              <RemoveKey
                busy={remove.isPending}
                remove={() => remove.mutate()}
              />
            )}
          </div>
        </div>
      ) : source.rules_only ? (
        rules
      ) : (
        <>
          <ol>
            <Step number={1} title="Make an account" text={source.one!}>
              <div className="row">
                <a
                  className={hot(1)}
                  href={source.signup}
                  target="_blank"
                  rel="noreferrer"
                  onClick={() => setStep(2)}
                >
                  Open sign-up
                </a>
                <button type="button" onClick={() => setStep(2)}>
                  I have one
                </button>
              </div>
              <div className="cn-password">
                <button type="button" onClick={() => void suggest()}>
                  {password ? "Make another one" : "Suggest a strong password"}
                </button>
                {password && (
                  <p role="status">
                    <code>{password.text}</code>{" "}
                    <span className="muted">
                      {password.copied ? "Copied. " : ""}Let your browser or
                      password manager save it. We don’t.
                    </span>
                  </p>
                )}
              </div>
            </Step>
            <Step number={2} title="Copy your key" text={source.two!}>
              <a
                className={hot(2)}
                href={source.keys}
                target="_blank"
                rel="noreferrer"
                onClick={() => setStep(3)}
              >
                Open the key page
              </a>
            </Step>
            <Step number={3} title="Paste it here" text={source.three!}>
              <button
                type="button"
                className={hot(3)}
                disabled={unread || connect.isPending}
                onClick={() => void paste()}
              >
                {connect.isPending ? "Checking…" : "Paste and connect"}
              </button>
              {rules}
              {field && (
                <form
                  className="row cn-field"
                  autoComplete="off"
                  aria-label={`Your ${source.name} key`}
                  onSubmit={(e) => {
                    e.preventDefault();
                    setSaid("");
                    connect.mutate(typed);
                  }}
                >
                  <label>
                    {source.id === "alpaca" ? "Key ID or secret key" : "Key"}
                    <input
                      type="password"
                      autoComplete="new-password"
                      value={typed}
                      onChange={(e) => setTyped(e.target.value)}
                      required
                    />
                  </label>
                  <button disabled={unread || connect.isPending}>
                    Connect
                  </button>
                  <small className="muted">
                    The browser did not let Studio read the clipboard. Paste
                    here.
                  </small>
                </form>
              )}
            </Step>
          </ol>
          <p className="muted">
            {source.openbb
              ? "OpenBB keeps this key in its own file, ~/.openbb_platform/user_settings.json. Other programs running as you can read it."
              : page.store
                ? `Your key stays in this computer’s password store and goes only to ${source.name}.`
                : `This computer has no password store Studio can use, so the key is forgotten when Studio closes. It goes only to ${source.name}.`}
          </p>
        </>
      )}
    </section>
  );
}
