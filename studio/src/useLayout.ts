import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post } from "./api";
import { defaultSections, type Section } from "./layout";
import type { components } from "./schema";

export type Layout = components["schemas"]["Layout"];
export type Pin = components["schemas"]["Pin"];
export type PinTarget = components["schemas"]["PinTarget"];
export type PinAction = components["schemas"]["PinChange"]["action"];

export const samePin = (a: PinTarget, b: PinTarget) =>
  a.kind === b.kind &&
  a.key === b.key &&
  (a.project ?? "") === (b.project ?? "");

export function useLayout() {
  const client = useQueryClient();
  const query = useQuery({
    queryKey: ["layout"],
    queryFn: ({ signal }) => api<Layout>("/layout", signal),
    staleTime: 60_000,
  });
  const store = (value: Layout) => client.setQueryData(["layout"], value);
  const arrange = useMutation({
    // One at a time, so each change carries the revision the last one returned.
    scope: { id: "layout" },
    mutationFn: (sections: Section[] | null) =>
      post<Layout>("/layout/sections", {
        revision: client.getQueryData<Layout>(["layout"])?.revision ?? 0,
        sections,
      }),
    onSuccess: store,
    onError: () => client.invalidateQueries({ queryKey: ["layout"] }),
  });
  const pinning = useMutation({
    scope: { id: "layout" },
    mutationFn: (change: { pin: PinTarget; action: PinAction }) =>
      post<Layout>("/layout/pins", change),
    onSuccess: store,
  });
  const note = useMutation({
    mutationFn: () => post<Layout>("/layout/noted"),
    onSuccess: store,
  });
  // A pending arrangement shows at once. A missing or unreadable one is the default.
  const sections =
    (arrange.isPending ? arrange.variables : query.data?.sections) ??
    defaultSections();
  const pins = query.data?.pins ?? [];
  return {
    loaded: !!query.data,
    loading: query.isPending,
    customised: !!query.data?.sections,
    noted: query.data?.noted ?? true,
    sections: sections as Section[],
    pins,
    error: query.error ?? arrange.error ?? pinning.error,
    arrange: (next: Section[] | null) => arrange.mutate(next),
    // A stored pin carries more than the server accepts back.
    pin: ({ kind, key, project, label }: PinTarget, action: PinAction) =>
      pinning.mutate({ pin: { kind, key, project, label }, action }),
    pinned: (pin: PinTarget) => pins.some((p) => samePin(p, pin)),
    dismissNote: () => note.mutate(),
  };
}
