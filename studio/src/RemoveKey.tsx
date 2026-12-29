/** Removing a key is one click, and asks once. */
import { useState } from "react";

export default function RemoveKey({
  busy,
  remove,
}: {
  busy: boolean;
  remove: () => void;
}) {
  const [sure, setSure] = useState(false);
  if (!sure)
    return (
      <button type="button" onClick={() => setSure(true)}>
        Remove key
      </button>
    );
  return (
    <>
      <span>Remove the key?</span>
      <button
        type="button"
        disabled={busy}
        onClick={() => {
          setSure(false);
          remove();
        }}
      >
        Yes, remove it
      </button>
      <button type="button" onClick={() => setSure(false)}>
        Keep it
      </button>
    </>
  );
}
