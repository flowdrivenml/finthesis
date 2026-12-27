/** Every source, its state and its terms, the reader's keys and own feeds. */
import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { post } from "./api";
import type { components } from "./schema";

type Schema = components["schemas"];
type Overview = Schema["NewsOverview"];
type Preview = Schema["FeedPreview"];
type Send = (path: string, body?: unknown) => void;

const checked = (value: string | null) =>
  value
    ? "Last checked " + new Date(value).toLocaleString("en-GB")
    : "Not checked yet.";

function Switch({
  id,
  name,
  enabled,
  send,
}: {
  id: string;
  name: string;
  enabled: boolean;
  send: Send;
}) {
  return (
    <label>
      <input
        type="checkbox"
        checked={enabled}
        onChange={(e) =>
          send("source", { source: id, enabled: e.target.checked })
        }
      />
      {name}
    </label>
  );
}

function Contact({ has, send }: { has: boolean; send: Send }) {
  const [email, setEmail] = useState("");
  return (
    <form
      className="news-contact"
      onSubmit={(e) => {
        e.preventDefault();
        send("contact", { email });
        setEmail("");
      }}
    >
      <p>
        {has
          ? "Contact saved. Filings are read for the US tickers you follow, such as AAPL."
          : "SEC asks for a contact email. It is kept on this computer and sent only to sec.gov."}
      </p>
      <input
        type="email"
        aria-label="Contact email for SEC"
        value={email}
        onChange={(e) => setEmail(e.target.value)}
        required
      />
      <button>Save</button>
      {has && (
        <button type="button" onClick={() => send("contact", { email: "" })}>
          Remove
        </button>
      )}
    </form>
  );
}

function KeyForm({
  source,
  send,
}: {
  source: Schema["KeySource"];
  send: Send;
}) {
  const fields =
    source.id === "fred"
      ? [["fred", "FRED API key"]]
      : [
          ["binance_key", "Binance API key"],
          ["binance_secret", "Binance secret key"],
        ];
  const [values, setValues] = useState<Record<string, string>>({});
  return (
    <form
      className="news-contact"
      onSubmit={(e) => {
        e.preventDefault();
        send("keys", values);
        setValues({});
      }}
    >
      <p>
        {source.id === "fred"
          ? "Off until you add your own free FRED key. It shows the dates of coming US releases."
          : "Off until you add your own free Binance key. Make a key that cannot trade or withdraw; Studio never needs more."}{" "}
        {source.has_key && "A key is saved."}
      </p>
      {fields.map(([name, label]) => (
        <input
          key={name}
          type="password"
          autoComplete="off"
          aria-label={label}
          placeholder={label}
          value={values[name] ?? ""}
          onChange={(e) => setValues({ ...values, [name]: e.target.value })}
          required
        />
      ))}
      <button>Save key</button>
      {source.has_key && (
        <button
          type="button"
          onClick={() =>
            send("keys", Object.fromEntries(fields.map(([n]) => [n, ""])))
          }
        >
          Remove key
        </button>
      )}
    </form>
  );
}

function OwnFeeds({ data, send }: { data: Overview; send: Send }) {
  const [url, setUrl] = useState("");
  const [name, setName] = useState("");
  const preview = useMutation({
    mutationFn: () => post<Preview>("/news/feeds/preview", { url }),
    onSuccess: (found) => setName(found.title),
  });
  const bring = useMutation({
    mutationFn: async (file: File) =>
      post<{ added: number }>("/news/feeds/import", {
        text: await file.text(),
      }),
    onSuccess: () => send("feeds/refresh-list"),
  });
  return (
    <section aria-label="Your feeds">
      <h2>Your own feeds</h2>
      <ul>
        {data.feeds.map((f) => (
          <li key={f.id}>
            <strong>{f.name}</strong>
            <span>{f.error || f.url}</span>
            <button onClick={() => send("feeds/remove", { id: f.id })}>
              Remove
            </button>
          </li>
        ))}
      </ul>
      <form
        className="news-contact"
        onSubmit={(e) => {
          e.preventDefault();
          preview.mutate();
        }}
      >
        <input
          type="url"
          aria-label="Feed address"
          placeholder="https://…"
          value={url}
          onChange={(e) => {
            setUrl(e.target.value);
            preview.reset();
          }}
          required
        />
        <button disabled={preview.isPending}>Preview</button>
      </form>
      {preview.error && <p role="alert">{preview.error.message}</p>}
      {preview.data && (
        <div className="news-contact">
          <p>
            {preview.data.count} items. {preview.data.titles.join(" · ")}
          </p>
          <input
            aria-label="Feed name"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <button
            onClick={() => {
              send("feeds/add", { url: preview.data.url, name });
              preview.reset();
              setUrl("");
            }}
          >
            Add feed
          </button>
        </div>
      )}
      <div className="news-contact">
        <label>
          Import OPML
          <input
            type="file"
            accept=".opml,.xml"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) bring.mutate(file);
              e.target.value = "";
            }}
          />
        </label>
        {data.feeds.length > 0 && (
          <a href="/api/v1/news/feeds/export" download>
            Export OPML
          </a>
        )}
        {bring.data && <p role="status">Added {bring.data.added} feeds.</p>}
        {bring.error && <p role="alert">{bring.error.message}</p>}
      </div>
    </section>
  );
}

export default function NewsSources({
  data,
  send,
  reread,
}: {
  data: Overview;
  send: Send;
  reread: () => void;
}) {
  const feeds: Send = (path, body) =>
    path === "feeds/refresh-list" ? reread() : send(path, body);
  return (
    <details className="news-sources">
      <summary>Sources</summary>
      <ul>
        {data.sources.map((s) => (
          <li key={s.id}>
            <Switch id={s.id} name={s.name} enabled={s.enabled} send={send} />
            <span>
              Every {Math.round(s.every_seconds / 60)} min.{" "}
              {checked(s.checked_at)}
            </span>
            <a href={s.terms} target="_blank" rel="noreferrer">
              Terms
            </a>
            {(s.needs_contact || s.has_contact) && (
              <Contact has={s.has_contact} send={send} />
            )}
          </li>
        ))}
        {data.keyed.map((s) => (
          <li key={s.id}>
            <Switch id={s.id} name={s.name} enabled={s.enabled} send={send} />
            <span>{s.has_key ? checked(s.checked_at) : "No key."}</span>
            <a href={s.terms} target="_blank" rel="noreferrer">
              Terms
            </a>
            {s.has_key && s.error && <p role="alert">{s.error}</p>}
            <KeyForm source={s} send={send} />
          </li>
        ))}
      </ul>
      <OwnFeeds data={data} send={feeds} />
    </details>
  );
}
