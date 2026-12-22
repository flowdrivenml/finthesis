import { useEffect, useState, type Dispatch, type SetStateAction } from "react";

/**
 * Session-scoped persistent state. Keys are namespaced by the caller
 * (page + environment/registry where relevant) so state never leaks
 * across environments or entities. Stored in sessionStorage so each
 * browser tab keeps its own workspace state. Values are JSON; invalid
 * or stale entries fall back to the initial value.
 */
export function usePersistentState<T>(
  key: string,
  initial: T,
): [T, Dispatch<SetStateAction<T>>] {
  const [value, setValue] = useState<T>(() => {
    try {
      const raw = sessionStorage.getItem(key);
      return raw === null ? initial : (JSON.parse(raw) as T);
    } catch {
      return initial;
    }
  });
  useEffect(() => {
    try {
      sessionStorage.setItem(key, JSON.stringify(value));
    } catch {
      // Storage full or unavailable: keep in-memory state only.
    }
  }, [key, value]);
  return [value, setValue];
}

export function clearPersistent(key: string) {
  sessionStorage.removeItem(key);
}
