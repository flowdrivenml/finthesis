import type { ReactNode } from "react";
import { printNames, type ColourSet } from "./art/index.ts";
import { Cover } from "./Cover";
import {
  artTitle,
  colourSets,
  lookFor,
  matchPrint,
  styles,
  type Choice,
  type ProjectStyle,
  type Saved,
  type Style,
} from "./look.ts";
import { isTopic, matchTopic, topicNames } from "./topic";
import "./covers.css";

const capital = (word: string) => word[0].toUpperCase() + word.slice(1);

/** Style, colours, drawing and title, with a preview. `value` is the choice
 * being edited; nothing is saved here. */
export function CoverEditor({
  name,
  title,
  value,
  onChange,
  fallback,
  project,
  disabled,
  folded,
  owner,
}: {
  name: string;
  title: string;
  value: Saved;
  onChange: (value: Saved) => void;
  /** What an unchosen cover looks like, when not the usual Prints. */
  fallback?: Style;
  project?: ProjectStyle;
  disabled?: boolean;
  /** Keep the controls closed until asked for, where space is short. */
  folded?: boolean;
  /** The project holding the user's own picture. */
  owner?: string;
}) {
  const shown = (saved: Saved) =>
    lookFor(name, saved ?? (fallback && { style: fallback }), project);
  const look = shown(value);
  const chosen = typeof value === "object" && value ? value : undefined;
  const picked =
    typeof value === "string" && isTopic(value) ? value : chosen?.art;
  // A change starts from the choice so far, or from what the name gives.
  const change = (part: Partial<Choice>) =>
    onChange({
      style: look.style,
      art: picked,
      colours: chosen?.colours,
      seed: chosen?.seed,
      title: look.title,
      // Choosing a drawing puts the picture aside; the title box does not.
      ...("title" in part && { picture: look.picture }),
      ...part,
    });
  const drawn = look.style === "prints" || look.style === "charts";
  const automatic =
    look.style === "charts" ? matchTopic(name) : matchPrint(name);
  const turn = Number(/#(\d+)$/.exec(look.seed)?.[1] ?? 0);
  return (
    <fieldset className="cover-editor" disabled={disabled}>
      <legend>
        <strong>
          Cover:{" "}
          {look.picture
            ? "Your picture"
            : drawn
              ? artTitle(look.art)
              : styles[look.style]}
        </strong>{" "}
        <span className="muted" aria-live="polite">
          {value
            ? "chosen by you"
            : automatic
              ? "matched to the name"
              : "default until the name matches a topic"}
        </span>
      </legend>
      <div className="cover-preview">
        <Cover look={{ ...look, title: false }} size="large" project={owner} />
        {look.title && title && (
          <span className="cover-title" aria-hidden="true">
            {title}
          </span>
        )}
      </div>
      <Controls folded={folded}>
        <div role="group" aria-label="Style" className="cover-choices">
          {(Object.keys(styles) as Style[]).map((style) => (
            <button
              key={style}
              type="button"
              className="cover-option"
              aria-pressed={!look.picture && style === look.style}
              onClick={() =>
                change({
                  style,
                  // The two styles with drawings do not share all of them.
                  art: style === "prints" || isTopic(picked) ? picked : null,
                })
              }
            >
              <Cover look={shown({ style, seed: look.seed })} />
              <span>{styles[style]}</span>
            </button>
          ))}
        </div>
        {look.style !== "charts" && (
          <div role="group" aria-label="Colours" className="cover-choices">
            <button
              type="button"
              aria-pressed={!chosen?.colours}
              onClick={() => change({ colours: null })}
            >
              Automatic
            </button>
            {colourSets.map((set) => (
              <button
                key={set}
                type="button"
                className="cover-option"
                aria-pressed={chosen?.colours === set}
                onClick={() => change({ colours: set })}
              >
                <Swatch set={set} />
                <span>{capital(set)}</span>
              </button>
            ))}
          </div>
        )}
        {drawn && (
          <label>
            Drawing
            <select
              value={picked ?? ""}
              onChange={(e) => change({ art: e.target.value || null })}
            >
              <option value="">
                Match the name ({artTitle(automatic ?? "tape")})
              </option>
              {(look.style === "charts" ? topicNames : printNames).map(
                (art) => (
                  <option key={art} value={art}>
                    {artTitle(art)}
                  </option>
                ),
              )}
            </select>
          </label>
        )}
        <label className="cover-check">
          <input
            type="checkbox"
            checked={look.title}
            onChange={(e) => change({ title: e.target.checked })}
          />
          Show the title on the cover
        </label>
        <div className="row">
          <button
            type="button"
            onClick={() => change({ seed: name + "#" + (turn + 1) })}
          >
            Shuffle
          </button>
          {value && (
            <button type="button" onClick={() => onChange(null)}>
              Choose for me
            </button>
          )}
        </div>
      </Controls>
    </fieldset>
  );
}

function Controls({
  folded,
  children,
}: {
  folded?: boolean;
  children: ReactNode;
}) {
  if (!folded) return <div className="cover-controls">{children}</div>;
  return (
    <details>
      <summary>Change cover</summary>
      <div className="cover-controls">{children}</div>
    </details>
  );
}

function Swatch({ set }: { set: ColourSet }) {
  return (
    <span className={"art swatch set-" + set} aria-hidden="true">
      {[0, 1, 2, 4].map((slot) => (
        <i key={slot} style={{ background: `var(--c${slot})` }} />
      ))}
    </span>
  );
}
