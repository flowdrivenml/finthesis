/** Helpers are off until the person chooses one here. */
import { useState, type FormEvent } from "react";
import { useMutation } from "@tanstack/react-query";
import { post } from "../api";
import { useHelpers } from "./Helper";
import { useChange, type Helpers, type Models } from "./model";
import { gigabytes, t } from "./texts";

const switches = ["explain", "comment", "suggest", "byhand"] as const;

export default function HelpersTab() {
  const { data, error } = useHelpers();
  if (error) return <p role="alert">{error.message}</p>;
  if (!data) return <p role="status">{t.loading}</p>;
  return (
    <div className="pr-columns pr-known-columns">
      <Choose saved={data} />
      <Agents />
    </div>
  );
}

function Choose({ saved }: { saved: Helpers }) {
  const [address, setAddress] = useState(saved.address ?? "");
  const [model, setModel] = useState(saved.other_model ?? "");
  const [port, setPort] = useState(String(saved.port));
  const [key, setKey] = useState("");
  const save = useChange((changes: Partial<Helpers>) => [
    "/practice/helpers",
    changes,
  ]);
  const models = useMutation({
    mutationFn: () =>
      post<Models>("/practice/helpers/models", { port: Number(port) }),
  });
  const agree = useChange(() => ["/practice/helpers/agree"]);
  const keep = useChange(
    () => ["/practice/helpers/key", { key }],
    () => setKey(""),
  );
  const forget = useChange(() => ["/practice/helpers/forget-key"]);
  const error = save.error ?? agree.error ?? keep.error ?? forget.error;
  return (
    <section className="panel pad stack">
      <h3>{t.helper}</h3>
      <p className="muted">{t.helperNote}</p>
      <div className="row" role="group" aria-label={t.helper}>
        {(["", "ollama", "other"] as const).map((kind) => (
          <button
            key={kind}
            aria-pressed={saved.kind === kind}
            onClick={() => save.mutate({ kind })}
          >
            {t.helperKind[kind || "none"]}
          </button>
        ))}
      </div>

      {saved.kind === "ollama" && (
        <>
          <p>{t.localNote}</p>
          <div className="row">
            <label>
              {t.port}
              <input
                inputMode="numeric"
                pattern="[0-9]{1,5}"
                value={port}
                onChange={(e) => setPort(e.target.value)}
              />
            </label>
            <button
              disabled={models.isPending}
              onClick={() => {
                if (Number(port) !== saved.port)
                  save.mutate({ port: Number(port) });
                models.mutate();
              }}
            >
              {t.lookModels}
            </button>
          </div>
          {models.error && <p role="alert">{models.error.message}</p>}
          {saved.model && <p>{t.chosenModel(saved.model)}</p>}
          {models.data && (
            <>
              {!models.data.models.length && <p>{t.noModels}</p>}
              <ul className="pr-cards">
                {models.data.models.map((each) => (
                  <li key={each.name} className="between">
                    <span className="pr-text">
                      {each.name}{" "}
                      <span className="muted">{gigabytes(each.size)}</span>
                    </span>
                    <button
                      aria-pressed={saved.model === each.name}
                      onClick={() => save.mutate({ model: each.name })}
                    >
                      {t.useModel}
                    </button>
                  </li>
                ))}
              </ul>
              {!!models.data.left_out && (
                <p className="muted">{t.leftOut(models.data.left_out)}</p>
              )}
            </>
          )}
        </>
      )}

      {saved.kind === "other" && (
        <>
          <form
            className="stack"
            onSubmit={(e: FormEvent) => {
              e.preventDefault();
              save.mutate({ address, other_model: model });
            }}
          >
            <label>
              {t.address}
              <input
                type="url"
                required
                maxLength={300}
                placeholder="https://api.example.com/v1"
                value={address}
                onChange={(e) => setAddress(e.target.value)}
              />
            </label>
            <label>
              {t.modelName}
              <input
                required
                maxLength={200}
                value={model}
                onChange={(e) => setModel(e.target.value)}
              />
            </label>
            <button type="submit">{t.save}</button>
          </form>
          {saved.address && (
            <>
              <form
                className="stack"
                onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  keep.mutate();
                }}
              >
                <label>
                  {t.keyFor(saved.company!)}
                  <input
                    type="password"
                    autoComplete="off"
                    required
                    value={key}
                    onChange={(e) => setKey(e.target.value)}
                  />
                </label>
                <p className="muted">
                  {saved.keeps_keys ? t.keyKept : t.keyForgotten}
                </p>
                <div className="row">
                  <button type="submit">{t.saveKey}</button>
                  {saved.has_key && (
                    <button type="button" onClick={() => forget.mutate()}>
                      {t.removeKey}
                    </button>
                  )}
                </div>
                {saved.has_key && <p role="status">{t.hasKey}</p>}
              </form>
              <div className="pr-answer">
                <p>
                  <strong>{t.goesTo(saved.company!)}</strong>
                </p>
                <p>{t.goesMore}</p>
                {saved.agreed ? (
                  <p role="status">{t.agreed}</p>
                ) : (
                  <button onClick={() => agree.mutate()}>{t.agree}</button>
                )}
              </div>
            </>
          )}
        </>
      )}

      {saved.kind && (
        <fieldset className="stack">
          <legend>{t.mayDo}</legend>
          {switches.map((name) => (
            <label key={name} className="row">
              <input
                type="checkbox"
                checked={saved[name]}
                onChange={(e) => save.mutate({ [name]: e.target.checked })}
              />
              {t.may[name]}
            </label>
          ))}
        </fieldset>
      )}
      {error && <p role="alert">{error.message}</p>}
    </section>
  );
}

function Agents() {
  const [copied, say] = useState("");
  return (
    <section className="panel pad stack">
      <h3>{t.agents}</h3>
      <p>{t.agentsNote}</p>
      <p className="pr-fading">{t.agentsSends}</p>
      <pre className="pr-code">
        {[
          "ft practice guide",
          "ft practice today",
          "ft practice weak",
          "ft practice suggest FILE",
        ].join("\n")}
      </pre>
      <p className="muted pr-text">{t.agentPrompt}</p>
      <button
        onClick={() =>
          navigator.clipboard.writeText(t.agentPrompt).then(
            () => say(t.copied),
            () => say(t.copyFailed),
          )
        }
      >
        {t.copyPrompt}
      </button>
      <p role="status">{copied}</p>
    </section>
  );
}
