import { useQuery } from "@tanstack/react-query";
import { api, type Project } from "./api";
import type { Pin } from "./useLayout";

/** Says which pins no longer resolve. Unknown is never reported as gone. */
export function useGone(pins: Pin[], projects: Project[] | undefined) {
  const studies = useQuery({
    queryKey: ["tracking", "studies", ""],
    queryFn: ({ signal }) =>
      api<{ study_id: string; project_id: string }[]>(
        "/tracking/studies",
        signal,
      ),
    enabled: pins.some((p) => p.kind === "study"),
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
      // Nothing is asked of the old storage, so these are never reported.
      case "dataset":
      case "recipe":
        return false;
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
