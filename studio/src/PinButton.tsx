import { Pin } from "lucide-react";
import { useLayout, type PinTarget } from "./useLayout";

export function PinButton({ target }: { target: PinTarget }) {
  const layout = useLayout();
  const on = layout.pinned(target);
  return (
    <button
      aria-pressed={on}
      title={
        on
          ? "Remove from the sidebar"
          : "Keep " + target.label + " in the sidebar"
      }
      disabled={!layout.loaded}
      onClick={() => layout.pin(target, on ? "unpin" : "pin")}
    >
      <Pin />
      {on ? "Pinned" : "Pin"}
    </button>
  );
}
