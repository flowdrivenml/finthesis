import { FolderInput } from "lucide-react";
import { importNext } from "../projects/importing.ts";
import { useDiscovery } from "./context";

/** Import this repository as a project. Importing downloads and runs nothing. */
export function OpenHere({ url, name }: { url: string; name?: string }) {
  // On a card there is only room for the picture.
  const { go } = useDiscovery();
  return (
    <button
      type="button"
      className={name ? "icon" : undefined}
      aria-label={name ? "Open " + name + " in FinThesis" : undefined}
      title={name ? "Open in FinThesis" : undefined}
      onClick={() => {
        importNext(url);
        go("/projects");
      }}
    >
      <FolderInput />
      {!name && "Open in FinThesis"}
    </button>
  );
}
