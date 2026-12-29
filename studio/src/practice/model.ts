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
export type MyCards = Schema["PracticeMyCards"];
export type Mine = Schema["PracticeMine"];
export type Notes = Schema["PracticeNotes"];
export type Note = Schema["PracticeNote"];
export type Imported = Schema["PracticeImported"];
export type Explained = Schema["PracticeExplained"];
export type Studied = Schema["PracticeStudied"];
export type Mentions = Schema["PracticeMentions"];
export type Source = Schema["PracticeNoteFields"]["source"];
export type Inbox = Schema["PracticeInbox"];
export type Suggested = Schema["PracticeSuggested"];
export type Helpers = Schema["PracticeHelpers"];
export type Models = Schema["PracticeModels"];
export type Help = Schema["PracticeHelp"];
export type AnkiCards = Schema["PracticeAnki"];
export type BroughtBack = Schema["PracticeBroughtBack"];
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
