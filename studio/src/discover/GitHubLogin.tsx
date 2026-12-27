/** Optional GitHub sign-in. Hidden unless this build has a client ID. */
import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post } from "../api";
import type { components } from "../schema";

type Status = components["schemas"]["LoginStatus"];

const KEY = ["discover", "login"];

export function GitHubLogin({ onStars }: { onStars?: (user: string) => void }) {
  const client = useQueryClient();
  const dialog = useRef<HTMLDialogElement>(null);
  const [now, setNow] = useState(() => Date.now() / 1000);
  const status = useQuery({
    queryKey: KEY,
    queryFn: ({ signal }) => api<Status>("/discover/login", signal),
    refetchInterval: (query) =>
      query.state.data?.state === "waiting" ? 2000 : false,
  });
  const act = useMutation({
    mutationFn: (action: "start" | "cancel" | "disconnect") =>
      post<Status>("/discover/login/" + action),
    onSuccess: (next) => client.setQueryData(KEY, next),
  });
  const login = status.data;
  const waiting = login?.state === "waiting";
  useEffect(() => {
    if (!waiting) {
      dialog.current?.close();
      return;
    }
    const timer = setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => clearInterval(timer);
  }, [waiting]);
  if (!login?.available) return null;
  const left = Math.max(0, Math.round((login.expires_at ?? now) - now));
  return (
    <section className="dc-login stack" aria-label="GitHub login">
      {login.state === "connected" ? (
        <>
          <p className="dc-login-who">
            <img
              src="/api/v1/discover/login/avatar"
              alt=""
              onError={(e) => (e.currentTarget.hidden = true)}
            />
            <strong>{login.username || "Connected to GitHub"}</strong>
          </p>
          <small className="muted">
            {login.search_remaining != null &&
              `${login.search_remaining} searches left now. `}
            {login.core_remaining != null &&
              `${login.core_remaining} other requests left. `}
            {!login.persistent && "You'll stay signed in until Studio closes. "}
            Disconnect forgets the login here. To revoke it, use{" "}
            <a href={login.revoke_url} target="_blank" rel="noreferrer">
              GitHub’s settings
            </a>
            .
          </small>
          {onStars && login.username && (
            <button type="button" onClick={() => onStars(login.username)}>
              Import my stars
            </button>
          )}
          <button type="button" onClick={() => act.mutate("disconnect")}>
            Disconnect
          </button>
        </>
      ) : (
        <>
          <button
            type="button"
            disabled={act.isPending}
            onClick={() => {
              act.mutate("start");
              dialog.current?.showModal();
            }}
          >
            Connect GitHub
          </button>
          <small className="muted">
            Optional. Faster refreshes. Reads public data only.
          </small>
          {login.message && <p role="status">{login.message}</p>}
        </>
      )}
      <dialog
        ref={dialog}
        aria-label="Connect GitHub"
        className="dc-login-dialog panel pad stack"
        onCancel={() => act.mutate("cancel")}
      >
        <h2>Connect GitHub</h2>
        {act.error ? (
          <p role="alert">{act.error.message}</p>
        ) : waiting ? (
          <>
            <p>Enter this code. Only ever enter it on github.com.</p>
            <p className="dc-login-code">{login.user_code}</p>
            <div className="row">
              <button
                type="button"
                onClick={() =>
                  void navigator.clipboard.writeText(login.user_code)
                }
              >
                Copy
              </button>
              <a
                className="button"
                href={login.verification_uri}
                target="_blank"
                rel="noreferrer"
              >
                Open GitHub
              </a>
            </div>
            <p className="muted">
              {Math.floor(left / 60)}:{String(left % 60).padStart(2, "0")} left
            </p>
          </>
        ) : (
          <p role="status">Asking GitHub for a code…</p>
        )}
        <button
          type="button"
          onClick={() => {
            act.mutate("cancel");
            dialog.current?.close();
          }}
        >
          Cancel
        </button>
      </dialog>
    </section>
  );
}
