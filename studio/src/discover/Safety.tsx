/** Cautions about trading bots, and the package check made before an install. */
import { useMutation, useQuery } from "@tanstack/react-query";
import { ShieldAlert } from "lucide-react";
import { post } from "../api";
import { describeError, type Card, type Schema } from "./model";
import { useDiscovery } from "./context";

export const BOT_WARNING =
  "Trading bots can steal wallet or exchange keys. Read the code and never enter a real private key to try it.";

export function BotWarning({ item, full }: { item: Card; full?: boolean }) {
  const { changed } = useDiscovery();
  const trust = useMutation({
    mutationFn: (trusted: boolean) =>
      post(`/discover/repositories/${item.id}/trust`, { trusted }),
    onSuccess: changed,
  });
  if (!item.bot) return null;
  return (
    <div className="dc-safety">
      {item.trusted ? (
        full && (
          <p>
            You marked this as trusted. FinThesis has not checked it, and this
            does not make it safe.
          </p>
        )
      ) : (
        <p className="dc-bot-warning">
          <ShieldAlert aria-hidden="true" />
          {BOT_WARNING}
        </p>
      )}
      {!!item.warnings?.length && (
        <details open={full}>
          <summary>
            {item.warnings.length} warning{" "}
            {item.warnings.length === 1 ? "sign" : "signs"}
          </summary>
          <ul>
            {item.warnings.map((sign) => (
              <li key={sign.sign}>
                <strong>{sign.sign}.</strong> {sign.evidence}
              </li>
            ))}
          </ul>
          <small className="muted">
            Signs are cautions read from public text, not proof of anything.
          </small>
        </details>
      )}
      {full && (
        <>
          <button
            type="button"
            disabled={trust.isPending}
            onClick={() => trust.mutate(!item.trusted)}
          >
            {item.trusted ? "Stop trusting" : "I trust this repository"}
          </button>
          <small className="muted">
            {item.trusted
              ? "Signs are read from the description and the README you opened."
              : "Your choice only. It lets suggestions include this bot and stops this warning. Signs are read from the description and the README you opened."}
          </small>
          {trust.error && <p role="alert">{describeError(trust.error)}</p>}
        </>
      )}
    </div>
  );
}

export function useSafety(
  packages: { distribution: string; version: string | null }[],
) {
  return useQuery({
    queryKey: ["discover", "safety", packages],
    queryFn: () =>
      post<Schema["Checked"][]>("/discover/packages/safety", { packages }),
    enabled: packages.length > 0,
    staleTime: 3_600_000,
  });
}

export function SafetyNotes({ checked }: { checked: Schema["Checked"][] }) {
  return (
    <>
      {checked
        .filter((item) => item.state === "blocked")
        .map((item) => (
          <p role="alert" key={item.distribution}>
            <strong>{item.distribution} is blocked.</strong> OSV reports it as
            malicious.{" "}
            {item.reports?.map((url) => (
              <a key={url} href={url} target="_blank" rel="noreferrer">
                Read the report
              </a>
            ))}
          </p>
        ))}
      {checked.some((item) => item.state === "unavailable") && (
        <p role="status">
          Could not check{" "}
          {checked
            .filter((item) => item.state === "unavailable")
            .map((item) => item.distribution)
            .join(", ")}{" "}
          against OSV. This does not mean the package is safe.
        </p>
      )}
    </>
  );
}
