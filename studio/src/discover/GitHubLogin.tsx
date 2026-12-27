/** Optional GitHub sign-in, at the top right of every page. Hidden unless this
 * build has a client ID. Showing it reads only what this computer knows. */
import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { LogIn, Star, Unplug } from "lucide-react";
import { api, post } from "../api";
import type { components } from "../schema";
import { useDismiss } from "../useDismiss";
import "./GitHubLogin.css";

type Status = components["schemas"]["LoginStatus"];

const KEY = ["discover", "login"];

export function GitHubLogin({ onStars }: { onStars: () => void }) {
  const client = useQueryClient();
  const dialog = useRef<HTMLDialogElement>(null);
  const menu = useDismiss();
  const [now, setNow] = useState(() => Date.now() / 1000);
  // The picture is fetched from GitHub only after a sign-in or opening the menu.
  const [fetch, setFetch] = useState(false);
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
    setFetch(true);
    const timer = setInterval(() => setNow(Date.now() / 1000), 1000);
    return () => clearInterval(timer);
  }, [waiting]);
  if (!login?.available) return null;
  const left = Math.max(0, Math.round((login.expires_at ?? now) - now));
  const close = () => menu.current?.removeAttribute("open");
  return (
    <div className="gh-login" role="group" aria-label="GitHub login">
      {login.state === "connected" ? (
        <details
          ref={menu}
          className="menu"
          onToggle={(e) => {
            if (!e.currentTarget.open) return;
            setFetch(true);
            void status.refetch();
          }}
        >
          <summary aria-label={"GitHub: " + (login.username || "connected")}>
            <Picture fetch={fetch} />
            <span>{login.username || "GitHub"}</span>
          </summary>
          <div className="menu-panel">
            <button
              type="button"
              onClick={() => {
                close();
                onStars();
              }}
            >
              <Star />
              My stars
            </button>
            <p className="muted">
              {login.search_remaining != null &&
                `${login.search_remaining} searches left now. `}
              {login.core_remaining != null &&
                `${login.core_remaining} other requests left. `}
              {login.search_remaining == null &&
                login.core_remaining == null &&
                "Remaining requests show after the next refresh or search. "}
              {!login.persistent &&
                "You'll stay signed in until Studio closes."}
            </p>
            <button type="button" onClick={() => act.mutate("disconnect")}>
              <Unplug />
              Disconnect
            </button>
            <p className="muted">
              Disconnect forgets the login here. To revoke it, use{" "}
              <a href={login.revoke_url} target="_blank" rel="noreferrer">
                GitHub’s settings
              </a>
              .
            </p>
          </div>
        </details>
      ) : (
        <>
          <button
            type="button"
            aria-label="Sign in with GitHub"
            title="Optional. Faster refreshes. Reads public data only."
            disabled={act.isPending}
            onClick={() => {
              act.mutate("start");
              dialog.current?.showModal();
            }}
          >
            <LogIn />
            <span>Sign in with GitHub</span>
          </button>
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
        <p className="muted">
          Optional. Faster refreshes. Reads public data only.
        </p>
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
    </div>
  );
}

function Picture({ fetch }: { fetch: boolean }) {
  const [failed, setFailed] = useState("");
  const address =
    "/api/v1/discover/login/avatar" + (fetch ? "?fetch=true" : "");
  return failed === address ? (
    <LogIn />
  ) : (
    <img src={address} alt="" onError={() => setFailed(address)} />
  );
}
