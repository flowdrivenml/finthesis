import { memo } from "react";
import { drawArt, toneFor, type ColourSet, type Drawn } from "./art/index.ts";
import "./art.css";

/** A drawn cover. It is decoration, so it is hidden from screen readers: the
 * title beside it must be real text. CSS paints it, so it follows the theme. */
export const Art = memo(function Art({
  art,
  seed,
  colours,
  small = true,
  turn = 0,
}: {
  art: Drawn;
  seed: string;
  colours?: ColourSet;
  small?: boolean;
  /** Pass a set's three inks around, so neighbours in one colour set differ. */
  turn?: number;
}) {
  const inks = [1, 2, 4];
  const slot = (of: number) => {
    const at = inks.indexOf(of);
    return at < 0 ? of : inks[(at + turn) % 3];
  };
  return (
    <svg
      className={"art set-" + (colours ?? toneFor(seed))}
      data-art={art}
      viewBox="0 0 600 384"
      preserveAspectRatio="xMidYMid slice"
      aria-hidden="true"
      focusable="false"
    >
      <rect className="f0" width="600" height="384" />
      {drawArt(art, seed, small).map((shape, i) => (
        <path
          key={i}
          d={shape.d}
          className={
            (shape.fill === null ? "" : "f" + slot(shape.fill)) +
            (shape.stroke === null ? "" : " s" + slot(shape.stroke))
          }
          strokeWidth={shape.width || undefined}
          fillOpacity={shape.opacity === 1 ? undefined : shape.opacity}
        />
      ))}
    </svg>
  );
});
