import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post } from "../api";
import type { components } from "../schema";

type Schema = components["schemas"];
export type CommunityState = Schema["CommunityState"];
export type Share = Schema["CommunityShare"];
export type Draft = Required<Schema["CommunityDraft"]>;
export type Post = Schema["CommunityPost"];

/** The shared words and the one switch. Read from this computer only. */
export const useCommunity = () =>
  useQuery({
    queryKey: ["community"],
    queryFn: ({ signal }) => api<CommunityState>("/community", signal),
  });

export const useShare = (project: string) =>
  useQuery({
    queryKey: ["community-share", project],
    queryFn: ({ signal }) =>
      api<Share>("/community/projects/" + project, signal),
    gcTime: 0,
  });

export type Entry = Schema["CommunityEntry"];
export type Saved = Schema["CommunitySaved"];

/** The copy on this computer. Nothing is downloaded by reading it. */
export const usePosts = (enabled: boolean) =>
  useQuery({
    queryKey: ["community-posts"],
    queryFn: ({ signal }) =>
      api<Schema["CommunityPosts"]>("/community/posts", signal),
    enabled,
  });

export const useSwitch = () => {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (enabled: boolean) => post("/community/switch", { enabled }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["community"] }),
  });
};

const relative = new Intl.RelativeTimeFormat("en-GB", { numeric: "auto" });

export function age(date: string, now = Date.now()) {
  const days = Math.max(0, Math.floor((now - Date.parse(date)) / 86_400_000));
  if (days < 7) return relative.format(-days, "day");
  if (days < 31) return relative.format(-Math.floor(days / 7), "week");
  if (days < 365) return relative.format(-Math.floor(days / 30.4), "month");
  return relative.format(-Math.floor(days / 365), "year");
}
