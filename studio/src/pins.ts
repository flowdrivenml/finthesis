/** Where a pinned item lives, and what was opened recently. */
import type { PinTarget } from "./useLayout";

export function pinPath(pin: PinTarget): string {
  switch (pin.kind) {
    case "project":
      return "/projects/" + encodeURIComponent(pin.key);
    case "notebook":
      return (
        "/notebooks/" +
        encodeURIComponent(pin.project ?? "") +
        "?show=" +
        encodeURIComponent(pin.key)
      );
    // Pins made before the old storage was removed.
    case "dataset":
      return "/my-data";
    case "recipe":
      return "/get-data";
    case "study":
      return "/studies";
  }
}

export type Recent = { label: string; path: string; kind: string };

export function addRecent(list: Recent[], item: Recent): Recent[] {
  return [item, ...list.filter((r) => r.path !== item.path)].slice(0, 6);
}

export function recent(scope: string): Recent[] {
  try {
    const list: unknown = JSON.parse(localStorage["recent:" + scope] ?? "[]");
    return Array.isArray(list)
      ? list.filter(
          (r): r is Recent =>
            typeof r?.label === "string" && typeof r?.path === "string",
        )
      : [];
  } catch {
    return [];
  }
}

export function remember(scope: string, item: Recent) {
  localStorage["recent:" + scope] = JSON.stringify(
    addRecent(recent(scope), item),
  );
}
