/** Every text of the Practice page, so that it can be translated in one place.
 *  Each sentence is written whole. Numbers and dates use the browser's own words. */
import type { Idea, Question, State } from "./model";

export const LOCALE = "en";

const relative = new Intl.RelativeTimeFormat(LOCALE, { numeric: "auto" });
const unit = (value: number, name: "day" | "week" | "month" | "year") =>
  new Intl.NumberFormat(LOCALE, {
    style: "unit",
    unit: name,
    unitDisplay: "long",
  }).format(value);
const scale = (days: number): [number, "day" | "week" | "month" | "year"] =>
  days < 14
    ? [days, "day"]
    : days < 60
      ? [Math.round(days / 7), "week"]
      : days < 730
        ? [Math.round(days / 30.4), "month"]
        : [Math.round(days / 365), "year"];
export const span = (days: number) => unit(...scale(days));
export const inDays = (days: number) => relative.format(...scale(days));
export const daysAgo = (days: number) => {
  const [value, name] = scale(days);
  return relative.format(-value, name);
};
export const date = (iso: string) =>
  new Date(iso + "T12:00:00Z").toLocaleDateString(LOCALE, {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
const sentence = (text: string) => text[0].toUpperCase() + text.slice(1);

export const stateName: Record<State, string> = {
  met: "Met",
  learning: "Learning",
  known: "Known",
  used: "Used",
  fading: "Fading",
};

export function why({ why }: Idea) {
  const { reason, times, span_days, ago_days } = why;
  if (reason === "saved") return "Saved, but never asked.";
  if (reason === "wrong") return "Your last answer was not right yet.";
  if (reason === "forgot_known")
    return "You knew it, but your last answer was wrong.";
  if (reason === "claimed")
    return "You said you already knew it, and then answered right.";
  if (reason === "old")
    return `You knew it, but the last time was ${daysAgo(ago_days)}.`;
  if (reason === "learning")
    return times === 1
      ? "Right once. Known needs right answers on several days, over some weeks."
      : `Right ${times} times, over ${span(span_days)}. Known needs right answers on several days, over some weeks.`;
  if (reason === "used")
    return times === 1
      ? "You knew it, and you have used it."
      : `Right ${times} times, over ${span(span_days)}, and you have used it.`;
  return `Right ${times} times, over ${span(span_days)}.`;
}

export const kindName: Record<Question["kind"], string> = {
  say: "Say it",
  formula: "Read a formula",
  number: "Read a number",
  code: "Formula and code",
  mistake: "Find the mistake",
  word: "Word",
};

export const ratingName = {
  forgot: "Forgot",
  hard: "Hard",
  knew: "Knew it",
} as const;

export const metKinds = {
  "": "Not said",
  paper: "A paper",
  article: "An article",
  page: "A page in Studio",
  notebook: "A notebook",
  "card set": "A card set",
  agent: "A coding agent",
} as const;

export const t = {
  title: "Practice",
  lead: "Five minutes a day, so you keep it in your own head.",
  tabs: {
    today: "Today",
    known: "What I know",
    subjects: "Subjects",
    mine: "My cards",
    helpers: "Helpers",
  },
  loading: "Opening your practice…",

  nr: (at: number, of: number) => `${at} of ${of}`,
  newOne: "New",
  wordQuestion: "What does this mean?",
  wordReverse: "Which word or phrase says this?",
  ownQuestion: (name: string) => `What is “${name}”? Say it in your own words.`,
  stuck: "Stuck on a part? Click it.",
  formula: "Parts of the formula",
  yourWords: "Write it in your own words",
  yourAnswer: "Your answer",
  chooseLine: "Choose a line",
  show: "Show the answer",
  check: "Check",
  dontKnow: "I don’t know",
  claim: "I already know this",
  right: "Right",
  wrong: "Not quite",
  compare: "Compare it with yours",
  fine: "Good to know",
  youWrote: "You wrote",
  noOwnAnswer:
    "You have not written what this means yet. You can do that in “What I know”.",
  source: "Source",
  how: "How did it go?",
  returns: (days: number) => sentence(inDays(days)),
  back: "Back",
  askedNow: "Asked because you wanted to",

  today: "Today",
  now: "Now",
  done: "Done",
  undo: "Undo the last answer",
  finished: "Done for today",
  nothing: "Nothing to ask today",
  nothingMore:
    "Turn on a subject, add an idea in “What I know”, or come back tomorrow.",
  summary: (stronger: number, total: number) =>
    stronger === total
      ? "All of today’s questions are getting stronger."
      : "Some come back soon, and that is how you learn them.",
  returnsOn: (days: number) => `Returns ${inDays(days)}`,
  byHand: "By hand today",
  didIt: "I did it",
  didItDone: "Done",

  all: "All",
  search: "Search your ideas",
  anySubject: "All subjects",
  show_: "Show",
  emptyMap:
    "Nothing here yet. An idea appears once you have been asked about it, or once you add it.",
  noMatch: "No idea matches.",
  previous: "Previous",
  next: "Next",
  shown: (from: number, to: number, total: number) =>
    `${from}–${to} of ${total}`,
  addIdea: "Add an idea",
  name: "Name",
  subject: "Subject",
  words: "In your words",
  wordsHint: "Explain it as you would to a friend",
  ownQuestionLabel: "Your question, if you want your own",
  add: "Add",
  added: "Added. We ask you tomorrow.",
  cancel: "Cancel",
  save: "Save",
  saved: "Saved",
  met: "Where you met it",
  metEdit: "Change this, or add other names",
  metKind: "Kind of place",
  metText: "Which one",
  link: "Link",
  openLink: "Open the link",
  also: "Other names, with commas between them",
  first: "Helps to know first",
  nobody: "Nothing named",
  findIdea: "Find an idea by name",
  takeOut: (name: string) => `Take out ${name}`,
  askNow: "Ask me now",
  claimed: "You said you know this. It counts after your next right answer.",
  use: "I applied it",
  example: "My own example",
  usedIt: "I used it",
  useText: "Your example, or where you used it",
  useHint: "It shows as Used once it is also Known.",
  history: "Your answers",
  merge: "Merge with another idea",
  mergeHint:
    "Use this when two entries are the same idea. The same sign with another meaning is another idea. You can undo it.",
  mergeInto: (name: string) => `Merge into ${name}`,
  merged: "Merged into this one",
  unmerge: (name: string) => `Undo the merge of ${name}`,
  remove: "Remove this idea",
  removeSure: "Remove it? Its answers are kept.",

  subjectsNote:
    "Questions from different subjects are mixed. You see at most two new things a day, so it stays small.",
  counts: (known: number, shaky: number, fresh: number) =>
    `${known} known, ${shaky} shaky, ${fresh} new`,
  on: "On",
  off: "Off",
  cards: (count: number) =>
    count === 1 ? "Show 1 question" : `Show ${count} questions`,
  badge: "Show how many are waiting in the sidebar",

  newCard: "New card",
  cardQuestion: "Question",
  cardAnswer: "Answer",
  cardLink: "Link to where it came from, if there is one",
  addCard: "Add the card",
  myCards: "Your cards",
  noCards: "No cards of your own yet.",
  noAnswerYet: "No answer written yet.",
  edit: "Edit",
  pause: "Pause",
  resume: "Resume",
  paused: "Paused",
  removeCard: "Remove",
  removeCardSure: "Remove this card? Its answers are kept.",
  paperLineSetting:
    "In a paper, show how many of your ideas are in its summary",
  notes: "Notes",
  notesNote: (folder: string) =>
    `Notes are never asked. Each one is a Markdown file in ${folder}`,
  searchNotes: "Search your notes",
  noNotes:
    "No notes yet. Select text in a paper, an article or Study, and choose “Add to notes”.",
  noNoteMatch: "No note matches.",
  newNote: "Write a note",
  noteText: "Note",
  noteBroken: "This file is not in the form of a note. It was left as it is.",
  noteRemove: "Remove this note",
  noteRemoveSure: "Remove this note? Its file stays, ending in .removed.",
  toStudy: "Study this",
  move: "Move your practice",
  moveNote:
    "One readable file with your ideas, cards, notes and answers. Taking it in adds what is missing and changes nothing that is here.",
  moveOut: "Save everything to a file",
  moveIn: "Take in a file",
  tooBig: "This file is too large.",
  movedIn: (ideas: number, answers: number, notes: number) =>
    `Taken in. Ideas and cards: ${ideas}. Answers: ${answers}. Notes: ${notes}.`,

  selected: "Selected text",
  explain: "Explain",
  addNote: "Add to notes",
  addStudy: "Add to study",
  shortcut: "Press Alt and P for Practice actions on the selected text.",
  close: "Close",
  tooLong: "Choose a shorter piece.",
  noted: "Saved to your notes.",
  nothingExplains: "No card explains this yet.",
  explainNoHelper: "These are your cards. No model was asked.",
  chooseHelper: "Choose a helper",
  whatMeans: (piece: string) => `What does “${piece}” mean?`,
  whatFormula: "What does this formula say?",
  firstQuestion: "Your first question",
  yourAnswerOptional: "The answer in your words, if you like",
  studied: "Added. We ask you tomorrow.",
  studiedThere: (name: string) => `“${name}” is already one of the ideas.`,
  open: "Open it",
  paperLine: (found: number, known: number, fading: number) =>
    [
      found === 1
        ? "1 idea from your map is in this summary."
        : `${found} ideas from your map are in this summary.`,
      fading
        ? fading === 1
          ? `You know ${known}, one is fading.`
          : `You know ${known}, ${fading} are fading.`
        : `You know ${known}.`,
    ].join(" "),
  hideLine: "Do not show this",

  waiting: "Waiting for you",
  waitingNote:
    "Suggested by someone else. Nothing here is asked until you keep it. Check each one: it can be wrong.",
  suggestedBy: (who: string) => `From ${who}`,
  similar: (other: string) => `Looks like a card you have: ${other}`,
  keep: "Keep",
  discard: "Discard",

  localModel: "your local model",
  askWho: (who: string) => `Ask ${who}`,
  helperAction: {
    explain: "Explain it another way",
    comment: "Comment on my answer",
    suggest: "Suggest cards like this",
    byhand: "Suggest something else",
  },
  waitingFor: (who: string) => `Waiting for ${who}. You can go on without it.`,
  from: (who: string) => `From ${who}. It can be wrong.`,
  whatRight: "Right:",
  whatMissing: "Missing:",
  suggested: (count: number) =>
    count === 1
      ? "1 card is waiting for you under “My cards”."
      : `${count} cards are waiting for you under “My cards”.`,
  used: (sent: number, received: number) =>
    `Used ${sent} tokens to send and ${received} to answer.`,

  helper: "Helper",
  helperNote:
    "Everything in Practice works without one. You always answer first, and a helper never grades, keeps a card or marks anything as known.",
  helperKind: {
    none: "None",
    ollama: "A model on this computer (Ollama)",
    other: "A company’s model, with my key",
  },
  localNote:
    "Nothing leaves this computer. Studio talks only to Ollama here, and never downloads a model.",
  port: "Port",
  lookModels: "Look for models",
  useModel: "Use",
  chosenModel: (name: string) => `Chosen: ${name}`,
  noModels:
    "Ollama has no model on this computer. To get one, run “ollama pull” with its name yourself. Models are often several gigabytes.",
  leftOut: (count: number) =>
    count === 1
      ? "1 model is not offered, because it runs on Ollama’s servers."
      : `${count} models are not offered, because they run on Ollama’s servers.`,
  address: "Address",
  modelName: "Model name",
  keyFor: (company: string) => `Your key for ${company}`,
  keyKept: "It is kept in your system’s password store, never in a file.",
  keyForgotten:
    "No system password store was found. The key is forgotten when Studio closes.",
  saveKey: "Save the key",
  removeKey: "Remove the key",
  hasKey: "A key is saved.",
  goesTo: (company: string) => `The text you select goes to ${company}.`,
  goesMore:
    "When you ask about a card, the card and your answer go there too. Nothing is sent until you press a button.",
  agree: "I agree",
  agreed: "You agreed.",
  mayDo: "What it may do",
  may: {
    explain: "Explain things another way, after you answered",
    comment: "Comment on your answer, without a grade",
    suggest: "Suggest new cards, which wait for your yes",
    byhand: "Suggest something to do by hand",
  },

  agents: "Coding agents",
  agentsNote:
    "Claude Code, Codex and others can suggest cards with the ft command. There is no command to answer, grade or keep a card.",
  agentsSends: "A coding agent sends what it reads to its own company.",
  agentPrompt:
    "Look at what we did today. Suggest at most five things I should know myself, not only you. Read `ft practice guide` first. One idea per card, in plain English. Send them with `ft practice suggest`. Do not answer or grade anything for me.",
  copyPrompt: "Copy a prompt",
  copied: "Copied.",
  copyFailed: "Could not copy. Select the text above instead.",

  anki: "Anki, for your phone",
  ankiNote:
    "Optional. A card you send to Anki is asked only there, so it is never asked twice.",
  ankiChoose: "What to send",
  ankiOwn: "Your own cards",
  ankiSend: "Send to Anki",
  inAnki: "In Anki",
  inAnkiCount: (count: number) =>
    count === 1 ? "1 card is in Anki." : `${count} cards are in Anki.`,
  ankiFile: "Download the file for Anki",
  ankiImport:
    "Open it in Anki. A new file later updates the same cards and does not double them. A question with new numbers each time is there as three fixed examples.",
  ankiAnswers: "Bring answers back",
  ankiAnswersNote:
    "Sync your phone with Anki on this computer, keep Anki open, then press the button. It needs the AnkiConnect add-on. Add-ons are other people’s programs: decide for yourself. Studio does not install it, only reads your FinThesis cards, and never asks for your AnkiWeb password.",
  ankiAddOn: "The AnkiConnect add-on on AnkiWeb",
  ankiBring: "Bring answers back",
  ankiBrought: (answers: number, missing: number) =>
    [
      answers === 1
        ? "1 new answer came back."
        : `${answers} new answers came back.`,
      ...(missing
        ? [
            missing === 1
              ? "1 card is not in Anki."
              : `${missing} cards are not in Anki.`,
          ]
        : []),
    ].join(" "),
  ankiButtons:
    "Again counts as Forgot, Hard as Hard, Good and Easy as Knew it. Of several presses on one day, only the first counts.",
  ankiList: "Cards in Anki",
  ankiRemove:
    "A card you take back is asked here again. Remove it in Anki too, or it is asked in both places.",
  takeBack: "Take back",
  takeAllBack: "Take all back",
  inAnkiNow: (count: number) =>
    count === 1
      ? "1 of its questions is in Anki. Manage it under “My cards”."
      : `${count} of its questions are in Anki. Manage them under “My cards”.`,
} as const;

export const gigabytes = (bytes: number) =>
  new Intl.NumberFormat(LOCALE, {
    style: "unit",
    unit: "gigabyte",
    maximumFractionDigits: 1,
  }).format(bytes / 1e9);
