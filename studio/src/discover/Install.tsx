/** Hand the chosen distributions to the existing reviewed package manager. */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import * as Dialog from "@radix-ui/react-dialog";
import { PackagePlus, X } from "lucide-react";
import { api, post } from "../api";
import { useEnvironments } from "../Environments";
import { PackageManager, type Pending } from "../PackageManager";
import { normalizeName } from "../packages";
import { describeError, type Schema } from "./model";
import { SafetyNotes, useSafety } from "./Safety";
import { useDiscovery, type Selected } from "./context";

const requirement = (item: Selected) =>
  item.version ? `${item.distribution}==${item.version}` : item.distribution;

function Review({ target }: { target: string }) {
  const { selection, drop } = useDiscovery();
  const [pending, setPending] = useState<Pending[]>(() =>
    selection.map((item) => ({
      name: item.distribution,
      requirement: requirement(item),
    })),
  );
  const environments = useEnvironments();
  const item = environments.data?.find((e) => e.id === target);
  const detail = useQuery({
    queryKey: ["environments", target],
    queryFn: ({ signal }) =>
      api<Schema["EnvironmentDetails"]>("/environments/" + target, signal),
  });
  if (detail.error) return <p role="alert">{describeError(detail.error)}</p>;
  if (!detail.data || !item)
    return <p role="status">Inspecting the environment…</p>;
  return (
    <PackageManager
      environment={target}
      python={item.python}
      installed={
        new Map(
          detail.data.packages.map((p) => [normalizeName(p.name), p.version]),
        )
      }
      requested={detail.data.lock?.requested ?? []}
      pending={pending}
      setPending={(next) => {
        const value = next(pending);
        setPending(value);
        // Applied or dropped packages leave the Discover selection too.
        for (const gone of pending)
          if (!value.some((p) => p.name === gone.name)) drop(gone.name);
      }}
      inUse={item.active ?? []}
      disabled={false}
    />
  );
}

function Create({ done }: { done: (id: string) => void }) {
  const { selection } = useDiscovery();
  const [name, setName] = useState("");
  const [python, setPython] = useState("3.13");
  const client = useQueryClient();
  const create = useMutation({
    mutationFn: () =>
      post<{ id: string }>("/environments/create", {
        name,
        python,
        packages: selection.map(requirement),
        offline: false,
      }),
    onSuccess: async ({ id }) => {
      await client.invalidateQueries({ queryKey: ["environments"] });
      done(id);
    },
  });
  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        create.mutate();
      }}
    >
      <h3>New environment with these packages</h3>
      <p className="muted mono">{selection.map(requirement).join("  ")}</p>
      <div className="row">
        <input
          required
          maxLength={64}
          pattern="[A-Za-z0-9][A-Za-z0-9_\-]*"
          aria-label="Environment name"
          placeholder="microstructure"
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <select
          aria-label="Python version"
          value={python}
          onChange={(e) => setPython(e.target.value)}
        >
          {["3.12", "3.13", "3.14"].map((v) => (
            <option key={v}>{v}</option>
          ))}
        </select>
        <button className="primary" disabled={create.isPending}>
          {create.isPending ? "Building…" : "Create environment"}
        </button>
      </div>
      <p className="muted">
        uv resolves and verifies the environment before it is published.
        Existing environments are not touched.
      </p>
      {create.error && <p role="alert">{describeError(create.error)}</p>}
    </form>
  );
}

export function SelectionTray({
  target,
  setTarget,
}: {
  target: string;
  setTarget: (id: string) => void;
}) {
  const { selection, drop, changed } = useDiscovery();
  const [open, setOpen] = useState(false);
  const [creating, create] = useState(false);
  const [created, setCreated] = useState("");
  const environments = useEnvironments();
  // A selection can be older than the last report, so it is asked again here.
  const safety = useSafety(
    open
      ? selection.map(({ distribution, version }) => ({
          distribution,
          version,
        }))
      : [],
  );
  const blocked = safety.data?.some((item) => item.state === "blocked");
  const protectedTarget = target === "standard";
  const close = () => {
    setOpen(false);
    create(false);
    setCreated("");
    void changed();
  };
  if (!selection.length && !open) return null;
  return (
    <>
      {selection.length > 0 && (
        <div className="dc-tray" role="region" aria-label="Selected packages">
          <strong>
            {selection.length} {selection.length === 1 ? "package" : "packages"}{" "}
            selected
          </strong>
          <span className="dc-chiprow">
            {selection.map((item) => (
              <button
                type="button"
                className="dc-filter-chip mono"
                key={item.distribution}
                title={"From " + item.repository}
                aria-label={"Deselect " + item.distribution}
                onClick={() => drop(item.distribution)}
              >
                {requirement(item)}
                <X />
              </button>
            ))}
          </span>
          <button
            type="button"
            className="primary"
            onClick={() => setOpen(true)}
          >
            <PackagePlus />
            Review for environment
          </button>
        </div>
      )}
      <Dialog.Root open={open} onOpenChange={(next) => !next && close()}>
        <Dialog.Portal>
          <Dialog.Overlay className="overlay" />
          <Dialog.Content className="panel dc-dialog dc-install env-page">
            <div className="between">
              <Dialog.Title asChild>
                <h2>Add to environment</h2>
              </Dialog.Title>
              <Dialog.Close className="icon" aria-label="Close">
                <X />
              </Dialog.Close>
            </div>
            <Dialog.Description className="muted">
              Nothing changes until you review the dependency plan and apply it.
            </Dialog.Description>
            <div className="row">
              <label className="row">
                Environment
                <select
                  value={target}
                  onChange={(e) => {
                    create(false);
                    setTarget(e.target.value);
                  }}
                >
                  {environments.data?.map((e) => (
                    <option
                      key={e.id}
                      value={e.id}
                      disabled={e.available === false}
                    >
                      {e.name} · Python {e.python}
                    </option>
                  ))}
                </select>
              </label>
              <button
                type="button"
                aria-pressed={creating}
                onClick={() => create(!creating)}
              >
                New environment
              </button>
            </div>
            {created && (
              <p role="status">
                Environment created and verified with your packages.
              </p>
            )}
            {safety.data && <SafetyNotes checked={safety.data} />}
            {safety.isError && (
              <p role="status">
                Could not check against OSV. This does not mean these packages
                are safe.
              </p>
            )}
            {safety.isLoading ? (
              <p role="status">Checking package names against OSV…</p>
            ) : blocked ? (
              <p>Remove the blocked package from your selection to continue.</p>
            ) : creating ? (
              <Create
                done={(id) => {
                  setTarget(id);
                  setCreated(id);
                  create(false);
                  for (const item of selection) drop(item.distribution);
                }}
              />
            ) : protectedTarget ? (
              <p>
                <strong>Standard research is protected.</strong> Choose an
                isolated environment, or create a new one containing these
                packages.
              </p>
            ) : (
              <Review key={target} target={target} />
            )}
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </>
  );
}
