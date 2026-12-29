import { useMutation, useQueryClient } from "@tanstack/react-query";
import { post } from "../api";
import type { components } from "../schema";

type Schema = components["schemas"];
export type Today = Schema["PracticeToday"];
export type Question = Schema["PracticeQuestion"];
export type Ideas = Schema["PracticeIdeas"];
export type Idea = Schema["PracticeIdea"];
export type Row = Schema["PracticeRow"];
export type Subjects = Schema["PracticeSubjects"];
export type State = Row["state"];
export type Rating = Schema["PracticeRate"]["rating"];
export type Go = (changes: Record<string, string>) => void;

/** A change, after which everything Practice shows is read again. */
export function useChange<T = void>(
  path: (value: T) => [string, unknown?],
  done?: () => void,
) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (value: T) => post<unknown>(...path(value)),
    onSuccess: () => done?.(),
    // Also after a refusal: another tab may have changed things.
    onSettled: () => client.invalidateQueries({ queryKey: ["practice"] }),
  });
}
