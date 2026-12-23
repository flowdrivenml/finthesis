/** Sidebar and palette entry for tools that run their own local server. */
import { api, post } from "./api";
import { editorTab } from "./notebooks";

type Opened = { state: string; url: string | null };

/** Opens the service in its own tab, or shows its page when that is not possible. */
export function openService(
  id: string,
  project: string,
  fallback: () => void,
): void {
  const tab = editorTab();
  const give = (result?: Opened) => {
    if (result?.state === "ready" && result.url && tab && !tab.closed)
      tab.location.replace(result.url);
    else {
      tab?.close();
      fallback();
    }
  };
  const opened =
    id === "mlflow"
      ? post<Opened>("/tracking/mlflow/open", {})
      : api<{ study_id: string; project_id: string; has_storage: boolean }[]>(
          "/tracking/studies" +
            (project ? "?project_id=" + encodeURIComponent(project) : ""),
        ).then((studies) => {
          // Only an unambiguous study opens directly.
          const ready = studies.filter((study) => study.has_storage);
          return ready.length === 1
            ? post<Opened>("/tracking/optuna/open", {
                project_id: ready[0].project_id,
                study_id: ready[0].study_id,
              })
            : undefined;
        });
  void opened.then(give, () => give());
}
