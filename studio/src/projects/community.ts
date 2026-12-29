import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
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
