import { useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { useMutation } from "@tanstack/react-query";
import { X } from "lucide-react";
import { post } from "../api";
import { EnvironmentSelect } from "../Environments";
import { categories, origins, selection, type Item } from "./model";

export type Change = "metadata" | "rename" | "delete";

export function ManageDialog({
  change,
  item,
  project,
  close,
  done,
}: {
  change: Change;
  item: Item;
  project: string;
  close: () => void;
  done: () => void;
}) {
  const [name, setName] = useState(item.name);
  const [details, setDetails] = useState({
    description: item.description,
    tags: item.tags,
    category: item.category === "custom" ? "" : item.category,
    preferred_environment: item.preferred_environment,
  });
  const save = useMutation({
    mutationFn: () =>
      post("/templates/change", {
        ...selection(item, project),
        ...(change === "metadata" ? details : {}),
        edit: true,
        rename: change === "rename" ? name : null,
        delete: change === "delete",
        metadata: change === "metadata",
      }),
    onSuccess: done,
  });
  const title = {
    metadata: "Edit template details",
    rename: "Rename template",
    delete: "Delete template",
  }[change];
  return (
    <Dialog.Root open onOpenChange={(open) => !open && close()}>
      <Dialog.Portal>
        <Dialog.Overlay className="overlay" />
        <Dialog.Content className="tpl-use">
          <div className="between">
            <Dialog.Title>{title}</Dialog.Title>
            <Dialog.Close asChild>
              <button type="button" className="icon" aria-label="Close">
                <X />
              </button>
            </Dialog.Close>
          </div>
          <Dialog.Description>
            {change === "delete"
              ? `Remove the ${origins[item.scope].toLowerCase()} template “${item.title}” (${item.editor}) from the library? Its files move to the template history folder. Notebooks created from it, and the notebook it was saved from, stay as they are.`
              : change === "rename"
                ? "Notebooks already created from this template are unchanged."
                : "The notebook source is not changed."}
          </Dialog.Description>
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              save.mutate();
            }}
          >
            {change === "rename" && (
              <label>
                New template name
                <input
                  required
                  pattern="[a-zA-Z0-9][a-zA-Z0-9_\-]{0,95}"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
              </label>
            )}
            {change === "metadata" && (
              <>
                <label>
                  Description
                  <input
                    maxLength={256}
                    value={details.description}
                    onChange={(e) =>
                      setDetails({ ...details, description: e.target.value })
                    }
                  />
                </label>
                <label>
                  Category
                  <select
                    value={details.category}
                    onChange={(e) =>
                      setDetails({ ...details, category: e.target.value })
                    }
                  >
                    <option value="">Custom research</option>
                    {Object.entries(categories)
                      .filter(([key]) => key !== "custom")
                      .map(([key, [value]]) => (
                        <option key={key} value={key}>
                          {value}
                        </option>
                      ))}
                  </select>
                </label>
                <label>
                  Tags
                  <input
                    maxLength={128}
                    value={details.tags}
                    onChange={(e) =>
                      setDetails({ ...details, tags: e.target.value })
                    }
                  />
                </label>
                <EnvironmentSelect
                  inherit
                  label="Preferred environment"
                  value={details.preferred_environment}
                  onChange={(preferred_environment) =>
                    setDetails({ ...details, preferred_environment })
                  }
                />
              </>
            )}
            {save.error && <p role="alert">{save.error.message}</p>}
            <div className="row">
              <button className="primary" disabled={save.isPending}>
                {change === "delete"
                  ? "Confirm deletion"
                  : change === "rename"
                    ? "Save name"
                    : "Save details"}
              </button>
              <button type="button" onClick={close}>
                Cancel
              </button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
