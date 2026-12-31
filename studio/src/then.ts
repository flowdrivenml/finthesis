/** What happens with new data: the last choice, for every page that orders some. */
import { useState } from "react";

const REMEMBERED = "get-data";

export type Then = {
  then: "notebook" | "download";
  project: string;
  editor: "marimo" | "jupyter";
  format: "original" | "standard";
};

function remembered(): Then {
  const usual: Then = {
    then: "notebook",
    project: "",
    editor: "marimo",
    format: "original",
  };
  try {
    return { ...usual, ...JSON.parse(localStorage[REMEMBERED] ?? "{}") };
  } catch {
    return usual;
  }
}

export function useThen(): [Then, (changes: Partial<Then>) => void] {
  const [then, setThen] = useState(remembered);
  return [
    then,
    (changes) => {
      const next = { ...then, ...changes };
      setThen(next);
      localStorage[REMEMBERED] = JSON.stringify(next);
    },
  ];
}
