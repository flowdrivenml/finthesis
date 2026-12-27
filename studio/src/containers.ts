/** Opening an app that runs in containers, from a card or the sidebar. */
import { api, post } from "./api";
import { editorTab } from "./notebooks";
import type { components } from "./schema";

export type Container = components["schemas"]["ContainerStatus"];
type Opened = components["schemas"]["OpenResult"];

/** Tells an open Apps page to read its state again. */
export const CHANGED = "finthesis:apps-changed";
const changed = () => window.dispatchEvent(new Event(CHANGED));

/**
 * Starts the app if needed and shows it in a new tab. The tab is opened at once,
 * inside the click, so the browser does not block it.
 *
 * `fallback` shows the app's page: when it is not installed, has not been
 * introduced yet (`notice`), or did not start.
 */
export function openContainer(
  id: string,
  fallback: (reason: "notice" | "page") => void,
  accepted = false,
): void {
  const tab = editorTab();
  const path = "/apps/containers/" + encodeURIComponent(id);
  const leave = (reason: "notice" | "page") => {
    tab?.close();
    fallback(reason);
  };
  void (async () => {
    if (accepted) await post(path + "/notice");
    const before = await api<Container>(path);
    if (!before.installed) return leave("page");
    if (!before.notice_seen) return leave("notice");
    const opened = await post<Opened>(path + "/open");
    changed();
    let url = opened.url;
    if (opened.state === "starting") {
      let status: Container;
      do {
        await new Promise((done) => setTimeout(done, 1000));
        status = await api<Container>(path);
      } while (status.state === "busy");
      url = status.state === "running" ? status.url : "";
      changed();
    }
    if (url && tab && !tab.closed) tab.location.replace(url);
    else leave("page");
  })().catch(() => leave("page"));
}
