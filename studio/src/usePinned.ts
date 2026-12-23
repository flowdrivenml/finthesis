import { useQueries, useQuery } from "@tanstack/react-query";
import { api, ApiError, type Project } from "./api";
import type { Pin } from "./useLayout";

/** Says which pins no longer resolve. Unknown is never reported as gone. */
export function useGone(pins: Pin[], projects: Project[] | undefined) {
  const recipes = useQuery({
    queryKey: ["pinned-recipes"],
    queryFn: ({ signal }) =>
      api<{ family: string; recipes: string[] }[]>("/workflows", signal),
    enabled: pins.some((p) => p.kind === "recipe"),
  });
  const studies = useQuery({
    queryKey: ["tracking", "studies", ""],
    queryFn: ({ signal }) =>
      api<{ study_id: string; project_id: string }[]>(
        "/tracking/studies",
        signal,
      ),
    enabled: pins.some((p) => p.kind === "study"),
  });
  const datasets = pins.filter((p) => p.kind === "dataset");
  const found = useQueries({
    queries: datasets.map((pin) => ({
      queryKey: ["pinned-dataset", pin.key],
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        api("/datasets/" + pin.key.split("/")[1], signal).then(
          () => false,
          (error) => {
            if (
              error instanceof ApiError &&
              [404, 409, 422].includes(error.status)
            )
              return true;
            throw error;
          },
        ),
      staleTime: 60_000,
    })),
  });
  return (pin: Pin): boolean => {
    switch (pin.kind) {
      case "project":
        return !!projects && !projects.some((p) => p.id === pin.key);
      case "notebook":
        return (
          !!projects &&
          !projects.some(
            (p) => p.id === pin.project && p.notebooks.includes(pin.key),
          )
        );
      case "dataset":
        return found[datasets.indexOf(pin)]?.data === true;
      case "recipe":
        return (
          !!recipes.data &&
          !recipes.data.some((f) =>
            f.recipes.some((name) => f.family + "/" + name === pin.key),
          )
        );
      case "study":
        return (
          !!studies.data &&
          !studies.data.some(
            (s) => s.study_id === pin.key && s.project_id === pin.project,
          )
        );
    }
  };
}
