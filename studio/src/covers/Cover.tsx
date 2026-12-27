import { useState } from "react";
import { Art } from "./Art";
import type { Size } from "./draw";
import type { Print } from "./art/index.ts";
import type { Look } from "./look.ts";
import { CoverTitle, NotebookCover } from "./NotebookCover";
import { pictureUrl } from "./picture.ts";
import type { Topic } from "./topic";
import "./covers.css";

/** A cover as decoration. `title` is drawn over it only when the user asked
 * for that; the same words must also be real text beside the cover. */
export function Cover({
  look,
  title,
  size = "small",
  project,
}: {
  look: Look;
  title?: string;
  size?: Size;
  /** Needed to show a picture of the user's own. */
  project?: string;
}) {
  const heading = look.title ? title : undefined;
  const [broken, setBroken] = useState<string>();
  if (look.picture && project && broken !== look.picture)
    return (
      <span className={"cover " + size} data-style="picture">
        <img
          src={pictureUrl(project, look.picture)}
          alt=""
          onError={() => setBroken(look.picture)}
        />
        {heading && <CoverTitle text={heading} />}
      </span>
    );
  if (look.style === "charts")
    return (
      <NotebookCover
        topic={look.art as Topic}
        seed={look.seed}
        size={size}
        title={heading}
      />
    );
  const art = look.style === "prints" ? (look.art as Print) : look.style;
  return (
    <span
      className={"cover " + size}
      data-style={look.style}
      data-art={look.style === "prints" ? look.art : undefined}
    >
      <Art
        art={art}
        seed={look.seed}
        colours={look.colours}
        small={size === "small"}
      />
      {size === "large" && <span className="cover-label">Illustration</span>}
      {heading && <CoverTitle text={heading} />}
    </span>
  );
}
