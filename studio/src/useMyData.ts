/** The datasets from one source, a page at a time, for the page of that source. */
import { useInfiniteQuery } from "@tanstack/react-query";
import { api } from "./api";
import type { components } from "./schema";

export function useMyData(filters: Record<string, string>) {
  return useInfiniteQuery({
    queryKey: ["my-data", filters],
    initialPageParam: 0,
    queryFn: ({ signal, pageParam }) =>
      api<components["schemas"]["MyPage"]>(
        "/my-data?" +
          new URLSearchParams({ ...filters, cursor: String(pageParam) }),
        signal,
      ),
    getNextPageParam: (page) => page.cursor,
  });
}
