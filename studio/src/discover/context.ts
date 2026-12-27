import { createContext, useContext } from "react";
import type { Card, Overview } from "./model";

export type Selected = {
  distribution: string;
  version: string | null;
  repository: string;
};

export type Discovery = {
  overview: Overview | undefined;
  environment: string;
  categories: ReadonlyMap<string, string>;
  /** Specialization ids to their short names. */
  specializations: ReadonlyMap<string, string>;
  selection: Selected[];
  choose: (item: Selected) => void;
  drop: (distribution: string) => void;
  go: (path: string) => void;
  open: (repository: number) => void;
  /** Remove from suggestions, with a chance to undo. */
  remove: (item: Card) => void;
  /** Whether general tools are listed below trading results. */
  tools: boolean;
  showTools: (show: boolean) => void;
  /** Re-read the catalogue after a change. */
  changed: () => Promise<unknown>;
};

export const DiscoveryContext = createContext<Discovery | null>(null);

export function useDiscovery(): Discovery {
  const value = useContext(DiscoveryContext);
  if (!value) throw new Error("Discover context is missing.");
  return value;
}
