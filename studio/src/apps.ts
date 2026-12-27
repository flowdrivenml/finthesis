/** The Apps page's data and the one list of recommended tools. */
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api, post } from "./api";
import { openContainer } from "./containers";
import { openService } from "./services";
import type { components } from "./schema";

export type AppList = components["schemas"]["AppList"];
export type AppItem = components["schemas"]["AppItem"];
export type Suggestion = components["schemas"]["SuggestionItem"];
export type Review = components["schemas"]["AppReview"];
export type Job = components["schemas"]["InstallJob"];
export type OpenPlan = components["schemas"]["AppOpenPlan"];
export type FlathubApp = components["schemas"]["FlathubApp"];

export const labels: Record<string, string> = {
  open_source: "Open source",
  free: "Free to use",
  account: "Needs an account",
};

export const withProject = (path: string, project: string) =>
  project ? path + "?project=" + encodeURIComponent(project) : path;

export const useApps = (project: string, enabled = true) =>
  useQuery({
    queryKey: ["apps", project],
    queryFn: ({ signal }) =>
      api<AppList>(withProject("/apps", project), signal),
    enabled,
    // Changing project keeps the list on screen while it is read again.
    placeholderData: keepPreviousData,
  });

export const iconPath = (id: string) =>
  "/api/v1/apps/icon/" + encodeURIComponent(id);

/** Studio's own pages open here. Everything else is started by the server. */
export async function openApp(
  app: AppItem,
  project: string,
  navigate: (path: string) => void,
): Promise<string> {
  if (app.opens === "container") {
    openContainer(app.id, (reason) =>
      navigate(
        "/apps?app=" + app.id + (reason === "notice" ? "&notice=1" : ""),
      ),
    );
    return "";
  }
  if (app.opens === "service") {
    openService(app.id, project, () => navigate("/" + app.id));
    return "";
  }
  if (app.opens === "notebook") {
    navigate("/notebooks");
    return "";
  }
  await post<OpenPlan>("/apps/open", {
    tool: app.id,
    project: project || null,
  });
  return "Asked " + app.name + " to open.";
}
