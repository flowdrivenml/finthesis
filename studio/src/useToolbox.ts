import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import type { components } from "./schema";

export type Toolbox = components["schemas"]["Toolbox"];
export type Found = components["schemas"]["ToolboxApp"];

export const statusLabel: Record<Found["status"], string> = {
  built_in: "Built in",
  installed: "Installed",
  found: "Found",
  not_found: "Not found",
};

export const useToolbox = (enabled = true) =>
  useQuery({
    queryKey: ["toolbox"],
    queryFn: ({ signal }) => api<Toolbox>("/toolbox", signal),
    staleTime: 60_000,
    enabled,
  });
