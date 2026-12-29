/** Writes a post about a project. Studio sends nothing: GitHub's own form does. */
import { useEffect, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { post, type Project } from "../api";
import {
  useCommunity,
  useShare,
  type CommunityState,
  type Draft,
  type Post,
  type Share,
} from "./community.ts";
import "./Community.css";

export function ShareResearch({
  project,
  close,
}: {
  project: Project;
  close: () => void;
}) {
  const community = useCommunity();
  const start = useShare(project.id);
  const heading = useRef<HTMLHeadingElement>(null);
  const failed = community.error ?? start.error;
  useEffect(() => heading.current?.focus(), []);
  return (
    <section className="panel pad stack cm-share" aria-labelledby="cm-share">
      <div className="between">
        <h2 id="cm-share" ref={heading} tabIndex={-1}>
          Share this research
        </h2>
        <button onClick={close}>Close</button>
      </div>
      {failed && <p role="alert">{failed.message}</p>}
      {community.data && start.data && (
        <Writer
          project={project}
          state={community.data}
          start={start.data}
          close={close}
        />
      )}
    </section>
  );
}

const empty = (draft: Draft) =>
  !draft.title.trim() &&
  !draft.code &&
  !draft.removed.length &&
  !Object.values(draft.answers).some((text) => text.trim());

function Writer({
  project,
  state,
  start,
  close,
}: {
  project: Project;
  state: CommunityState;
  start: Share;
  close: () => void;
}) {
  const { words } = state;
  const client = useQueryClient();
  const where = "/community/projects/" + project.id;
  const [draft, setDraft] = useState<Draft>(() => ({
    kind: "research",
    title: project.description.slice(0, 200),
    answers: {},
    code: "",
    removed: [],
    ...start.draft,
    topic: start.draft?.topic || start.suggested,
  }));
  const [saved, setSaved] = useState(Boolean(start.draft));
  const waiting = useRef<number | undefined>(undefined);
  const unsaved = useRef<Draft | undefined>(undefined);
  const keep = useRef(() => {});
  keep.current = () => {
    window.clearTimeout(waiting.current);
    const next = unsaved.current;
    unsaved.current = undefined;
    if (!next) return;
    void post(where + (empty(next) ? "/forget" : "/save"), next)
      .then(() => {
        setSaved(!empty(next));
        client.setQueryData<Share>(
          ["community-share", project.id],
          (old) => old && { ...old, draft: empty(next) ? null : next },
        );
      })
      .catch(() => setSaved(false));
  };
  useEffect(() => () => keep.current(), []);
  const change = (changes: Partial<Draft>) => {
    const next = { ...draft, ...changes };
    setDraft(next);
    read.reset();
    unsaved.current = next;
    window.clearTimeout(waiting.current);
    waiting.current = window.setTimeout(() => keep.current(), 500);
  };
  // Kept apart from the request, so the post stays while it is read again.
  const [shown, show] = useState<Post>();
  const read = useMutation({
    mutationFn: (accepted: boolean) =>
      post<Post>(where + "/post", { ...draft, accepted }),
    onSuccess: show,
  });
  const forget = useMutation({
    mutationFn: async () => {
      window.clearTimeout(waiting.current);
      unsaved.current = undefined;
      await post(where + "/forget");
      client.setQueryData<Share>(
        ["community-share", project.id],
        (old) => old && { ...old, draft: null },
      );
    },
    onSuccess: close,
  });
  if (shown)
    return (
      <Preview
        post={shown}
        accept={(accepted) => read.mutate(accepted)}
        change={() => {
          show(undefined);
          read.reset();
        }}
      />
    );
  const kinds = words.kinds.filter((kind) => kind.share);
  const kind = kinds.find((kind) => kind.id === draft.kind)!;
  const kept = start.data.filter((line) => !draft.removed.includes(line.id));
  const sources = [...new Set(kept.map((line) => line.source).filter(Boolean))];
  return (
    <form
      className="stack"
      onSubmit={(event) => {
        event.preventDefault();
        keep.current();
        read.mutate(false);
      }}
    >
      <fieldset>
        <legend>What is it?</legend>
        <div className="row">
          {kinds.map((item) => (
            <button
              type="button"
              key={item.id}
              aria-pressed={item.id === draft.kind}
              onClick={() => change({ kind: item.id as Draft["kind"] })}
            >
              {item.label}
            </button>
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend>Topic</legend>
        <div className="row">
          {words.topics.map((topic) => (
            <button
              type="button"
              key={topic}
              aria-pressed={topic === draft.topic}
              onClick={() => change({ topic })}
            >
              {topic}
            </button>
          ))}
        </div>
      </fieldset>
      <label>
        Question
        <input
          value={draft.title}
          maxLength={200}
          required
          onChange={(e) => change({ title: e.target.value })}
        />
      </label>
      {kind.asks.map((ask) => (
        <label key={ask.id}>
          {ask.label}
          <textarea
            rows={3}
            required
            maxLength={20000}
            placeholder={ask.hint}
            value={draft.answers[ask.id] ?? ""}
            onChange={(e) =>
              change({
                answers: { ...draft.answers, [ask.id]: e.target.value },
              })
            }
          />
        </label>
      ))}
      <fieldset className="cm-data">
        <legend>Data, filled in for you</legend>
        {start.data.map((line) => (
          <label key={line.id} className="cm-check">
            <input
              type="checkbox"
              checked={!draft.removed.includes(line.id)}
              onChange={(e) =>
                change({
                  removed: e.target.checked
                    ? draft.removed.filter((id) => id !== line.id)
                    : [...draft.removed, line.id],
                })
              }
            />
            {line.text}
          </label>
        ))}
        <p className="muted">
          {start.data.length
            ? "Only this description is shared, never the data." +
              (sources.length
                ? ` Others get it from ${sources.join(" and ")} themselves.`
                : "")
            : "FinThesis does not know which data this project uses, so it adds none."}
        </p>
        {start.restricted && <p>{start.restricted}</p>}
      </fieldset>
      {draft.kind === "research" && (
        <label>
          Your project on GitHub (optional)
          <input
            type="url"
            maxLength={300}
            placeholder="https://github.com/name/project"
            value={draft.code}
            onChange={(e) => change({ code: e.target.value })}
          />
          <span className="muted">
            Upload it yourself and give it the topic <code>finthesis</code>, so
            others can find it. FinThesis does not upload anything.
          </span>
        </label>
      )}
      <ul className="cm-rules muted">
        {words.rules.map((rule) => (
          <li key={rule}>{rule}</li>
        ))}
      </ul>
      <div className="row">
        <button
          className="primary"
          type="submit"
          disabled={read.isPending || !draft.topic}
        >
          See the post
        </button>
        {saved && (
          <button type="button" onClick={() => forget.mutate()}>
            Delete this text
          </button>
        )}
        <span className="muted">
          {!draft.topic
            ? "Choose a topic first."
            : saved
              ? "Kept on this computer until you delete it."
              : ""}
        </span>
      </div>
      {(read.error || forget.error) && (
        <p role="alert">{(read.error ?? forget.error)?.message}</p>
      )}
    </form>
  );
}

function Preview({
  post,
  accept,
  change,
}: {
  post: Post;
  accept: (accepted: boolean) => void;
  change: () => void;
}) {
  const [copied, setCopied] = useState<boolean>();
  const [ticked, tick] = useState(Boolean(post.url));
  const title = useRef<HTMLHeadingElement>(null);
  useEffect(() => title.current?.focus(), []);
  const blocked = post.findings.some((finding) => finding.blocking);
  const copy = () => {
    setCopied(undefined);
    // Also when the browser has no clipboard at all: the link still opens.
    void Promise.resolve()
      .then(() => navigator.clipboard.writeText(post.text))
      .then(
        () => setCopied(true),
        () => setCopied(false),
      );
  };
  return (
    <div className="stack cm-post">
      <p className="muted">
        {post.kind}, {post.topic}
      </p>
      <h3 ref={title} tabIndex={-1}>
        {post.title}
      </h3>
      {post.sections.map((section) => (
        <div key={section.heading}>
          <h4>{section.heading}</h4>
          <p>{section.text}</p>
        </div>
      ))}
      {post.findings.length ? (
        <div className="cm-found" role="alert">
          <strong>Look at these first</strong>
          <ul>
            {post.findings.map((finding, index) => (
              <li key={index}>
                {finding.field}: {finding.what}, <code>{finding.excerpt}</code>
              </li>
            ))}
          </ul>
          {blocked ? (
            <p>
              This cannot be sent as it is. Change it first. A key or password
              is never passed over.
            </p>
          ) : (
            <label className="cm-check">
              <input
                type="checkbox"
                checked={ticked}
                onChange={(e) => {
                  tick(e.target.checked);
                  accept(e.target.checked);
                }}
              />
              I read it. It is fine to send.
            </label>
          )}
        </div>
      ) : (
        <p className="cm-clear">
          We found no keys, private folders, emails or data in this text. This
          check cannot find everything, so please read it once yourself.
        </p>
      )}
      <div className="row">
        {post.url && (blocked || !post.findings.length || ticked) && (
          <a
            className="button primary"
            href={post.url}
            target="_blank"
            rel="noopener noreferrer"
            onClick={copy}
          >
            Copy and open GitHub
          </a>
        )}
        <button onClick={change}>Change it</button>
      </div>
      {post.url && (
        <p className="muted">
          {post.long
            ? "This text is too long for GitHub's address, so the form opens empty. Paste your text into it."
            : "GitHub opens with the form filled in. If a box is empty there, paste your text into it."}{" "}
          Studio sends nothing: you press the last button on GitHub.
        </p>
      )}
      <p aria-live="polite">
        {copied === true && "Copied."}
        {copied === false &&
          "Your browser did not allow copying. Select the text below and copy it."}
      </p>
      {copied === false && (
        <textarea
          aria-label="Text of the post"
          readOnly
          rows={10}
          value={post.text}
          onFocus={(e) => e.target.select()}
        />
      )}
    </div>
  );
}
