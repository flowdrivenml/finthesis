import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import { savedEnvironment } from "./environment";
import type { Overview } from "./model";

/** Read for navigation only, and only while it is on screen. Never contacts GitHub. */
export function useSpecializations(scope: string, enabled: boolean) {
  const target = savedEnvironment(scope);
  return useQuery({
    queryKey: ["discover", "overview", target],
    queryFn: ({ signal }) =>
      api<Overview>("/discover?environment=" + target, signal),
    enabled,
    staleTime: 30_000,
  });
}
