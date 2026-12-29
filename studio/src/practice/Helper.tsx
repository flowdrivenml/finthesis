/** The buttons that ask the chosen helper. Each use is a click, and it only gives text. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post } from "../api";
import type { Help, Helpers } from "./model";
import { t } from "./texts";

export function useHelpers(enabled = true) {
  return useQuery({
    enabled,
    queryKey: ["practice", "helpers"],
    queryFn: ({ signal }) => api<Helpers>("/practice/helpers", signal),
  });
}

/** Who gets the text, in the person's words. */
export const whoIs = (helpers: Helpers) =>
  helpers.kind === "ollama" ? t.localModel : helpers.company!;

type Action = "explain" | "comment" | "suggest" | "selection" | "byhand";

export default function Helper({
  actions,
  card,
  turn,
  text,
}: {
  actions: Action[];
  card?: string;
  turn?: number;
  text?: string;
}) {
  const helpers = useHelpers().data;
  const client = useQueryClient();
  const ask = useMutation({
    mutationFn: (action: Action) =>
      post<Help>("/practice/helpers/ask", { action, card, turn, text }),
    onSettled: () =>
      client.invalidateQueries({ queryKey: ["practice", "inbox"] }),
  });
  if (!helpers?.kind) return null;
  const on = {
    explain: helpers.explain,
    selection: helpers.explain,
    comment: helpers.comment,
    suggest: helpers.suggest,
    byhand: helpers.byhand,
  };
  const offered = actions.filter((action) => on[action]);
  if (!offered.length) return null;
  const found = ask.data;
  return (
    <div className="stack">
      <div className="row">
        {offered.map((action) => (
          <button
            key={action}
            disabled={ask.isPending}
            onClick={() => ask.mutate(action)}
          >
            {action === "selection"
              ? t.askWho(whoIs(helpers))
              : t.helperAction[action]}
          </button>
        ))}
      </div>
      {ask.isPending && <p role="status">{t.waitingFor(whoIs(helpers))}</p>}
      {ask.error && <p role="alert">{ask.error.message}</p>}
      {found && !ask.isPending && (
        <div className="pr-answer pr-from" aria-live="polite">
          <p className="muted">{t.from(found.who)}</p>
          {found.text && <p className="pr-note pr-text">{found.text}</p>}
          {found.right && (
            <p className="pr-text">
              <strong>{t.whatRight}</strong> {found.right}
            </p>
          )}
          {found.missing && (
            <p className="pr-text">
              <strong>{t.whatMissing}</strong> {found.missing}
            </p>
          )}
          {!!found.added && <p>{t.suggested(found.added)}</p>}
          {!!(found.tokens_in || found.tokens_out) && (
            <p className="muted">
              {t.used(found.tokens_in!, found.tokens_out!)}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
