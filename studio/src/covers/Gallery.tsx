/** Every drawing on one hidden page: /covers-check. Switch the theme in the
 * header to see the other one; the covers are not drawn again. */
import { useState } from "react";
import { Art } from "./Art";
import {
  brights,
  patternNames,
  printNames,
  tones,
  type ColourSet,
  type Drawn,
} from "./art/index.ts";
import { NotebookCover } from "./NotebookCover";
import { topicNames, topics } from "./topic";
import "./covers.css";

function Card({ art, colours }: { art: Drawn; colours: ColourSet }) {
  return (
    <figure>
      <span className="art-frame">
        <Art art={art} seed={art} colours={colours} />
      </span>
      <figcaption>{art}</figcaption>
    </figure>
  );
}

export default function Gallery() {
  const [chosen, choose] = useState<ColourSet | "mixed">("mixed");
  const colour = (i: number) =>
    chosen === "mixed" ? tones[i % tones.length] : chosen;
  return (
    <div className="stack">
      <div className="between">
        <h1>Cover drawings</h1>
        <label>
          Colours
          <select
            value={chosen}
            onChange={(e) => choose(e.target.value as ColourSet)}
          >
            <option value="mixed">Studio, all six in turn</option>
            {[...tones, ...brights].map((set) => (
              <option key={set}>{set}</option>
            ))}
          </select>
        </label>
      </div>
      <h2>Prints ({printNames.length})</h2>
      <div className="art-grid">
        {printNames.map((art, i) => (
          <Card key={art} art={art} colours={colour(i)} />
        ))}
      </div>
      {patternNames.map((art) => (
        <section key={art}>
          <h2>{art[0].toUpperCase() + art.slice(1)}</h2>
          <div className="art-grid">
            {tones.map((tone, i) => (
              <figure key={tone}>
                <span className="art-frame">
                  <Art art={art} seed={art + i} colours={colour(i)} />
                </span>
                <figcaption>
                  {art} {i + 1}
                </figcaption>
              </figure>
            ))}
          </div>
        </section>
      ))}
      <h2>Charts</h2>
      <div className="art-grid">
        {topicNames.map((topic) => (
          <figure key={topic}>
            <NotebookCover topic={topic} seed="topic" />
            <figcaption>{topics[topic][0]}</figcaption>
          </figure>
        ))}
      </div>
    </div>
  );
}
