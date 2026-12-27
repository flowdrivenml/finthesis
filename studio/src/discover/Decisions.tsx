import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Check, EyeOff, RotateCcw, Tag, X } from "lucide-react";
import { api, post } from "../api";
import { useDiscovery } from "./context";
import { describeError, type Card, type Schema } from "./model";

export type Decision = NonNullable<Card["decision"]>;
export type Reason = NonNullable<Schema["Judgement"]["reason"]>;

const REASONS: Record<Reason, string> = {
  "not-trading": "Not about trading",
  "not-useful": "Not useful to me",
};

/** The removal the reader can still take back or explain. */
export type Removal = {
  id: number;
  name: string;
  previous: Decision | null;
  reason: Reason | null;
};

export function decide(
  id: number,
  decision: Decision | null,
  reason: Reason | null = null,
) {
  return post(`/discover/repositories/${id}/decision`, { decision, reason });
}

export function HiddenLabel({ item }: { item: Card }) {
  if (item.decision !== "hidden") return null;
  return (
    <span className="dc-chip dc-warn">
      <EyeOff />
      Hidden from suggestions
    </span>
  );
}

/** One click removes; a removed repository offers the way back. */
export function RemoveButton({ item, text }: { item: Card; text?: boolean }) {
  const { remove, changed } = useDiscovery();
  const restore = useMutation({
    mutationFn: () => decide(item.id, null),
    onSuccess: changed,
  });
  const hidden = item.decision === "hidden";
  const label = hidden ? "Restore to suggestions" : "Remove from suggestions";
  return (
    <button
      type="button"
      className={text ? undefined : "icon dc-save"}
      aria-label={text ? undefined : `${label}: ${item.full_name}`}
      title={restore.error ? describeError(restore.error) : label}
      disabled={restore.isPending}
      onClick={() => (hidden ? restore.mutate() : remove(item))}
    >
      {hidden ? <RotateCcw /> : <EyeOff />}
      {text && label}
    </button>
  );
}

/** The reader's judgement that a repository belongs, whatever the rules say. */
export function TradingButton({
  item,
  compact,
}: {
  item: Card;
  compact?: boolean;
}) {
  const { changed } = useDiscovery();
  const tagged = item.decision === "trading";
  const tag = useMutation({
    mutationFn: () => decide(item.id, tagged ? null : "trading"),
    onSuccess: changed,
  });
  if (item.decision === "hidden") return null;
  return (
    <>
      <button
        type="button"
        className={compact ? "icon" : undefined}
        aria-pressed={tagged}
        aria-label={compact ? "Mark as trading: " + item.full_name : undefined}
        title={compact ? "Mark as trading" : undefined}
        disabled={tag.isPending}
        onClick={() => tag.mutate()}
      >
        {tagged ? <Check /> : <Tag />}
        {!compact && (tagged ? "Marked as trading" : "Mark as trading")}
      </button>
      {tag.error && <span role="alert">{describeError(tag.error)}</span>}
    </>
  );
}

/** Why the trading filter shows, or does not show, this repository. */
export function verdict(item: Card): string {
  if (item.relevance === "tool") return "General tool: no trading evidence";
  if (item.relevance === "unrelated") return "Not identified as trading";
  return "Trading: " + (item.evidence?.[0] ?? "no evidence recorded");
}

export function Why({ item }: { item: Card }) {
  const trading = item.relevance === "trading";
  return (
    <div className="dc-why">
      <details>
        <summary>{verdict(item)}</summary>
        {item.evidence?.length ? (
          <ul>
            {item.evidence.map((text) => (
              <li key={text}>{text}</li>
            ))}
          </ul>
        ) : (
          <p>No trading topic or phrase was found.</p>
        )}
        {trading && <TradingButton item={item} />}
      </details>
      {!trading && <TradingButton item={item} />}
    </div>
  );
}

export function RemovalNotice({
  removal,
  error,
  explain,
  undo,
  close,
}: {
  removal: Removal;
  error: unknown;
  explain: (reason: Reason) => void;
  undo: () => void;
  close: () => void;
}) {
  // The removed card takes keyboard focus with it, so offer Undo in its place.
  const first = useRef<HTMLButtonElement>(null);
  useEffect(() => first.current?.focus({ preventScroll: true }), [removal.id]);
  return (
    <div className="dc-notice" role="region" aria-label="Removed repository">
      <span role="status">
        Removed <strong>{removal.name}</strong> from suggestions.
      </span>
      <span className="row dc-notice-actions">
        <button type="button" className="primary" ref={first} onClick={undo}>
          Undo
        </button>
        {(Object.keys(REASONS) as Reason[]).map((reason) => (
          <button
            type="button"
            key={reason}
            aria-pressed={removal.reason === reason}
            onClick={() => explain(reason)}
          >
            {REASONS[reason]}
          </button>
        ))}
        <button
          type="button"
          className="icon"
          aria-label="Dismiss"
          onClick={close}
        >
          <X />
        </button>
      </span>
      {!!error && <span role="alert">{describeError(error)}</span>}
    </div>
  );
}

export function HiddenList() {
  const { changed, go, open } = useDiscovery();
  const [text, setText] = useState("");
  const list = useQuery({
    queryKey: ["discover", "hidden"],
    queryFn: ({ signal }) =>
      api<Schema["Hidden"][]>("/discover/hidden", signal),
  });
  const restore = useMutation({
    mutationFn: (id: number) => decide(id, null),
    onSuccess: changed,
  });
  const words = text.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = (list.data ?? []).filter((item) => {
    const haystack = `${item.name} ${item.description ?? ""}`.toLowerCase();
    return words.every((word) => haystack.includes(word));
  });
  return (
    <div className="stack">
      <div>
        <h2>Hidden repositories</h2>
        <p className="muted">
          You removed these from suggestions. Refreshing never brings them back.
        </p>
      </div>
      {(list.error || restore.error) && (
        <p role="alert">{describeError(list.error ?? restore.error)}</p>
      )}
      {list.data && !list.data.length ? (
        <div className="dc-empty">
          <EyeOff />
          <h2>Nothing hidden</h2>
          <p>
            Use “Remove from suggestions” on any repository to keep it out of
            Discover.
          </p>
          <button type="button" onClick={() => go("/discover")}>
            Explore the catalogue
          </button>
        </div>
      ) : (
        <>
          <input
            type="search"
            aria-label="Search hidden repositories"
            placeholder="Search hidden repositories…"
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          <ul className="dc-hidden">
            {shown.map((item) => (
              <li className="panel" key={item.id}>
                <span className="dc-hidden-name">
                  {item.cached ? (
                    <a
                      href={"/discover/repository/" + item.id}
                      onClick={(e) => {
                        if (e.metaKey || e.ctrlKey) return;
                        e.preventDefault();
                        open(item.id);
                      }}
                    >
                      {item.name}
                    </a>
                  ) : (
                    <strong>{item.name}</strong>
                  )}
                  <small className="muted">{item.description}</small>
                </span>
                <span>{item.reason ? REASONS[item.reason] : "No reason"}</span>
                <time dateTime={item.decided_at}>
                  {new Date(item.decided_at).toLocaleDateString()}
                </time>
                <button
                  type="button"
                  aria-label={"Restore " + item.name}
                  disabled={restore.isPending}
                  onClick={() => restore.mutate(item.id)}
                >
                  <RotateCcw />
                  Restore
                </button>
              </li>
            ))}
          </ul>
          {list.data && !shown.length && (
            <p className="muted">No hidden repository matches.</p>
          )}
        </>
      )}
    </div>
  );
}
