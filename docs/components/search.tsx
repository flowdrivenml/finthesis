"use client";
import { useEffect, useMemo, useState } from "react";
import {
  SearchDialog,
  SearchDialogContent,
  SearchDialogOverlay,
  SearchDialogHeader,
  SearchDialogIcon,
  SearchDialogInput,
  SearchDialogList,
  SearchDialogClose,
} from "fumadocs-ui/components/dialog/search";
import type { SharedProps } from "fumadocs-ui/contexts/search";
import { rank, type Section } from "@/lib/search";

export default function Search(props: SharedProps) {
  const [query, setQuery] = useState("");
  const [index, setIndex] = useState<Section[]>();
  const [error, setError] = useState<Error>();
  useEffect(() => {
    if (!props.open || index) return;
    const request = new AbortController();
    setError(undefined);
    fetch("/finthesis/search.json", { signal: request.signal })
      .then((response) => {
        if (!response.ok) throw Error("Unable to load the handbook index.");
        return response.json();
      })
      .then(setIndex)
      .catch((reason) => {
        if (!request.signal.aborted) setError(reason);
      });
    return () => request.abort();
  }, [props.open, index]);
  const items = useMemo(() => {
    if (!index || !query.trim()) return null;
    return rank(index, query).map(({ entry, snippet }) => {
      return {
        type: "page" as const,
        id: entry.url,
        url: entry.url,
        breadcrumbs: [...entry.trail, ...(entry.heading ? [entry.title] : [])],
        content: (
          <>
            <span>{entry.heading || entry.title}</span>
            {snippet && <span className="search-snippet">{snippet}</span>}
          </>
        ),
      };
    });
  }, [index, query]);
  return (
    <SearchDialog
      {...props}
      search={query}
      onSearchChange={setQuery}
      onSelect={() => setQuery("")}
      isLoading={!index && !error}
      error={error}
    >
      <SearchDialogOverlay />
      <SearchDialogContent>
        <SearchDialogHeader>
          <SearchDialogIcon />
          <SearchDialogInput />
          <SearchDialogClose />
        </SearchDialogHeader>
        <SearchDialogList items={items} />
      </SearchDialogContent>
    </SearchDialog>
  );
}
