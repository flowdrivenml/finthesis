/** What the Apps page shows for an app that runs in containers. */
import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import * as Dialog from "@radix-ui/react-dialog";
import { ExternalLink } from "lucide-react";
import { api, post } from "./api";
import type { AppItem, Job } from "./apps";
import { CHANGED, openContainer, type Container } from "./containers";

const path = (app: AppItem) => "/apps/containers/" + app.id;

export function useContainerChanges() {
  const client = useQueryClient();
  useEffect(() => {
    const read = () => {
      void client.invalidateQueries({ queryKey: ["apps"] });
      void client.invalidateQueries({ queryKey: ["apps-job"] });
    };
    window.addEventListener(CHANGED, read);
    return () => window.removeEventListener(CHANGED, read);
  }, [client]);
}

const changed = () => window.dispatchEvent(new Event(CHANGED));

function useAction<Body>(run: (body: Body) => Promise<unknown>) {
  return useMutation({ mutationFn: run, onSuccess: changed });
}

export function ContainerButton({
  app,
  state,
  install,
  open,
}: {
  app: AppItem;
  state: Container;
  install: () => void;
  open: () => void;
}) {
  if (state.state === "busy")
    return (
      <button disabled aria-label={"Working: " + app.name}>
        Working…
      </button>
    );
  const text = !state.installed
    ? state.state === "failed"
      ? "Retry"
      : "Install"
    : state.state === "running"
      ? "Open"
      : state.state === "failed"
        ? "Retry"
        : "Start and open";
  return (
    <button
      className={text === "Open" ? "" : "primary"}
      aria-label={(text === "Open" ? "Open " : text + ": ") + app.name}
      onClick={state.installed ? open : install}
    >
      {text}
    </button>
  );
}

/** The website, a problem and the one-click update, under the app's name. */
export function ContainerDetails({ app }: { app: AppItem }) {
  const state = app.container!;
  // Studio asks GitHub at most every few hours; this only prompts it to.
  useQuery({
    queryKey: ["container-check", app.id],
    queryFn: async () => {
      const found = await post<Container>(path(app) + "/check");
      if (found.update) changed();
      return found;
    },
    enabled: state.installed,
    staleTime: 3600_000,
    retry: false,
  });
  const update = useAction((version: string) =>
    post<Job>(path(app) + "/update", { version }),
  );
  return (
    <div className="app-container">
      {state.message && <p role="alert">{state.message}</p>}
      {state.update && state.state !== "busy" && (
        <p className="row">
          <button
            disabled={update.isPending}
            onClick={() => update.mutate(state.update!.version)}
          >
            Update to {state.update.version}
          </button>
          <small className="muted">
            {state.update.reviewed
              ? "Reviewed by FinThesis. "
              : "Not reviewed by FinThesis. "}
            The database is backed up first.
          </small>
        </p>
      )}
      {update.error && <p role="alert">{update.error.message}</p>}
      {app.website && (
        <a href={app.website} target="_blank" rel="noreferrer">
          Use the website instead <ExternalLink aria-hidden="true" />
          <small className="muted"> (external site)</small>
        </a>
      )}
    </div>
  );
}

export function ContainerMenu({ app }: { app: AppItem }) {
  const state = app.container!;
  const [shown, show] = useState<"log" | "remove">();
  const [copied, setCopied] = useState(false);
  const stop = useAction(() => post(path(app) + "/stop"));
  const stopWith = useAction((on: boolean) =>
    post(path(app) + "/settings", { stop_with_studio: on }),
  );
  const check = useAction(() => post(path(app) + "/check?force=true"));
  const copy = useMutation({
    mutationFn: async () => {
      const { password } = await post<{ password: string }>(
        path(app) + "/password",
      );
      await navigator.clipboard.writeText(password);
    },
    onSuccess: () => setCopied(true),
  });
  if (!state.installed && !state.data_kept) return null;
  const busy = state.state === "busy";
  const error = stop.error ?? stopWith.error ?? check.error ?? copy.error;
  return (
    <>
      {state.installed && (
        <>
          {state.state === "running" && (
            <button disabled={stop.isPending} onClick={() => stop.mutate({})}>
              Stop
            </button>
          )}
          <button onClick={() => copy.mutate()}>
            {copied ? "Password copied" : "Copy login password"}
          </button>
          <small className="muted">
            {app.name} asks for it once in each browser.
          </small>
          <button onClick={() => show("log")}>View log</button>
          <button
            disabled={busy || check.isPending}
            onClick={() => check.mutate({})}
          >
            {check.isSuccess && !state.update
              ? "Up to date: " + state.version
              : "Check for updates"}
          </button>
          <label className="row">
            <input
              type="checkbox"
              checked={state.stop_with_studio}
              onChange={(e) => stopWith.mutate(e.target.checked)}
            />
            Stop when Studio closes
          </label>
        </>
      )}
      <button disabled={busy} onClick={() => show("remove")}>
        {state.installed ? "Remove…" : "Delete kept data…"}
      </button>
      {error && <p role="alert">{error.message}</p>}
      {shown === "log" && <Log app={app} close={() => show(undefined)} />}
      {shown === "remove" && <Remove app={app} close={() => show(undefined)} />}
    </>
  );
}

function Panel({
  title,
  close,
  children,
}: {
  title: string;
  close: () => void;
  children: React.ReactNode;
}) {
  return (
    <Dialog.Root open onOpenChange={(open) => !open && close()}>
      <Dialog.Portal>
        <Dialog.Overlay className="app-shade" />
        <Dialog.Content
          className="app-dialog panel pad stack"
          aria-describedby={undefined}
        >
          <Dialog.Title asChild>
            <h2>{title}</h2>
          </Dialog.Title>
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function Log({ app, close }: { app: AppItem; close: () => void }) {
  const log = useQuery({
    queryKey: ["container-log", app.id],
    queryFn: ({ signal }) =>
      api<{ lines: string[] }>(path(app) + "/log", signal),
    staleTime: 0,
  });
  return (
    <Panel title={app.name + " log"} close={close}>
      {log.error && <p role="alert">{log.error.message}</p>}
      <pre className="app-log" tabIndex={0}>
        {log.isPending ? "Reading…" : log.data?.lines.join("\n") || "Empty."}
      </pre>
      <div className="row">
        <button onClick={() => void log.refetch()}>Read again</button>
        <Dialog.Close asChild>
          <button>Close</button>
        </Dialog.Close>
      </div>
    </Panel>
  );
}

function Remove({ app, close }: { app: AppItem; close: () => void }) {
  const state = app.container!;
  const [data, setData] = useState(!state.installed);
  const [sure, setSure] = useState(false);
  const remove = useMutation({
    mutationFn: () => post(path(app) + "/remove", { delete_data: data }),
    onSuccess: () => {
      changed();
      close();
    },
  });
  return (
    <Panel title={"Remove " + app.name} close={close}>
      <p>
        {state.installed
          ? "This removes its containers and programs. Your data is kept unless you choose otherwise."
          : "The app is removed. Its data is still on this computer."}
      </p>
      <p>
        Exchange keys are kept by your browser, not by Studio. Remove them in{" "}
        {app.name} or in your browser, and disable them at the exchange.
      </p>
      {state.installed && (
        <label className="row">
          <input
            type="checkbox"
            checked={data}
            onChange={(e) => {
              setData(e.target.checked);
              setSure(false);
            }}
          />
          Also delete its data
        </label>
      )}
      {sure && (
        <p role="alert">
          Layouts, journal, alerts, recorded history, passwords and backups will
          be deleted. This cannot be undone.
        </p>
      )}
      {remove.error && <p role="alert">{remove.error.message}</p>}
      <div className="row">
        <button
          className="primary"
          disabled={remove.isPending}
          onClick={() => (data && !sure ? setSure(true) : remove.mutate())}
        >
          {!data ? "Remove, keep data" : sure ? "Delete everything" : "Delete…"}
        </button>
        <Dialog.Close asChild>
          <button>Cancel</button>
        </Dialog.Close>
      </div>
    </Panel>
  );
}

/** Shown once, before the first time the app is opened. */
export function ContainerNotice({
  app,
  close,
  fallback,
}: {
  app: AppItem;
  close: () => void;
  fallback: () => void;
}) {
  return (
    <Panel title={"Before you open " + app.name} close={close}>
      <p>
        Tradoor is a separate project. It can place real orders if you connect
        an exchange. FinThesis does not check or control those orders.
      </p>
      <p className="muted">
        It asks for a login password once in this browser. Copy it first from
        the app’s menu.
      </p>
      <div className="row">
        <button
          className="primary"
          onClick={() => {
            openContainer(app.id, fallback, true);
            close();
          }}
        >
          Open {app.name}
        </button>
        <Dialog.Close asChild>
          <button>Cancel</button>
        </Dialog.Close>
      </div>
    </Panel>
  );
}
