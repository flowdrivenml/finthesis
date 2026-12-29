/** Posts on the same topic. The whole list is downloaded and searched here. */
import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { post, type Project } from "../api";
import type { components } from "../schema";
import {
  age,
  useCommunity,
  usePosts,
  useShare,
  useSwitch,
  type Saved,
} from "./community.ts";
import "./Community.css";

const ADDRESS =
  /^https:\/\/github\.com\/flowdrivenml\/finthesis\/discussions\/\d+$/;

export function Others({
  project,
  sharing,
}: {
  project: Project;
  /** Beside the share window, where an empty topic is said in one line. */
  sharing: boolean;
}) {
  const community = useCommunity();
  const enabled = community.data?.enabled === true;
  return enabled ? (
    <Panel
      project={project}
      sharing={sharing}
      topics={community.data!.words.topics}
      kinds={community.data!.words.kinds}
    />
  ) : null;
}

function Panel({
  project,
  sharing,
  topics,
  kinds,
}: {
  project: Project;
  sharing: boolean;
  topics: string[];
  kinds: components["schemas"]["CommunityKind"][];
}) {
  const client = useQueryClient();
  const share = useShare(project.id);
  const list = usePosts(true);
  const turn = useSwitch();
  const [chosen, choose] = useState("");
  const [more, showMore] = useState(20);
  // Choosing a topic in the share window wins over an earlier choice here.
  const written = share.data?.draft?.topic || "";
  const [before, setBefore] = useState(written);
  if (written !== before) {
    setBefore(written);
    choose("");
  }
  const look = useMutation({
    mutationFn: () =>
      post<components["schemas"]["CommunityPosts"]>("/community/look"),
    onSuccess: (found) => client.setQueryData(["community-posts"], found),
  });
  // A project is never broken by this part.
  if (!share.data || !list.data) return null;
  const topic = chosen || written || share.data.suggested;
  const saved: Saved | null | undefined = list.data.saved;
  const found = (saved?.posts ?? []).filter(
    (entry) => entry.topic === topic && ADDRESS.test(entry.url),
  );
  const about = topic.toLowerCase();
  const button = (
    <button disabled={look.isPending} onClick={() => look.mutate()}>
      {look.isPending
        ? "Looking…"
        : saved
          ? "Look for new posts"
          : "Look for others"}
    </button>
  );
  const picker = (
    <label className="cm-topic">
      Topic
      <select
        value={topic}
        onChange={(e) => {
          choose(e.target.value);
          showMore(20);
        }}
      >
        <option value="" disabled>
          Choose a topic
        </option>
        {topics.map((name) => (
          <option key={name}>{name}</option>
        ))}
      </select>
    </label>
  );
  const trouble = look.error && <p role="alert">{look.error.message}</p>;
  if (saved && !found.length) {
    // No box for nothing: one line in the share window, or after asking.
    if (!sharing && !look.data) return null;
    return (
      <section className="stack cm-others" aria-label="Others on this topic">
        <p role="status">
          {topic
            ? `Nobody has written about ${about} yet. You could be the first.`
            : "Choose a topic to see who else works on it."}
        </p>
        <div className="row">
          {!sharing && picker}
          {button}
        </div>
        {trouble}
      </section>
    );
  }
  return (
    <section className="panel pad stack cm-others" aria-labelledby="cm-others">
      <div>
        <h2 id="cm-others">Others on this topic</h2>
        <p className="muted" aria-live="polite">
          {saved
            ? `${found.length} ${found.length === 1 ? "post" : "posts"} about ${about}`
            : "See who else works on this."}
        </p>
      </div>
      {!sharing && picker}
      {saved && (
        <ul>
          {found.slice(0, more).map((entry) => {
            const kind = kinds.find((kind) => kind.id === entry.kind);
            return (
              <li key={entry.url}>
                <span className="cm-kind" data-kind={entry.kind}>
                  {kind?.label}
                </span>
                <h3>{entry.title}</h3>
                <p className="muted">
                  {[
                    entry.author,
                    age(entry.date),
                    entry.replies === 1
                      ? "1 reply"
                      : `${entry.replies} replies`,
                  ]
                    .filter(Boolean)
                    .join(", ")}
                </p>
                <a
                  className="button"
                  href={entry.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label={"Open on GitHub: " + entry.title}
                >
                  Open
                </a>
              </li>
            );
          })}
        </ul>
      )}
      {found.length > more && (
        <button onClick={() => showMore(more + 20)}>Show more</button>
      )}
      <p className="muted">
        Studio downloads the whole list and searches it here. Nobody sees what
        you work on.
        {saved &&
          ` List from ${new Date(saved.fetched).toLocaleDateString("en-GB", {
            day: "numeric",
            month: "long",
            year: "numeric",
          })}.`}
      </p>
      <div className="row">
        {button}
        <button
          onClick={() => turn.mutate(false)}
          title="Off in every project. A project's Settings turns it on again."
        >
          Turn off everywhere
        </button>
      </div>
      {trouble}
      {turn.error && <p role="alert">{turn.error.message}</p>}
    </section>
  );
}

export function OthersSetting() {
  const community = useCommunity();
  const turn = useSwitch();
  if (!community.data) return null;
  return (
    <section className="panel pad stack">
      <h2>Others on this topic</h2>
      <label className="row">
        <input
          type="checkbox"
          checked={turn.isPending ? turn.variables : community.data.enabled}
          onChange={(e) => turn.mutate(e.target.checked)}
        />
        Show posts from others, in every project
      </label>
      <p className="muted">
        Studio asks GitHub only when you press the button, and downloads the
        whole public list.
      </p>
      {turn.error && <p role="alert">{turn.error.message}</p>}
    </section>
  );
}
