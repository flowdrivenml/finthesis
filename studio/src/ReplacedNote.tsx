/** Said once on the current data pages, until dismissed. */
import { useState } from "react";

const KEY = "studio:replaced-note-dismissed";

export default function ReplacedNote() {
  const [shown, show] = useState(() => localStorage.getItem(KEY) !== "true");
  if (!shown) return null;
  return (
    <div className="replaced-note" role="note">
      <p>This page still works. It will be replaced by Data sources.</p>
      <button
        type="button"
        onClick={() => {
          localStorage.setItem(KEY, "true");
          show(false);
        }}
      >
        Dismiss
      </button>
    </div>
  );
}
