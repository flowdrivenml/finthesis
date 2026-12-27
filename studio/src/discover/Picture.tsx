import { Art } from "../covers/Art";
import type { Print } from "../covers/art/index.ts";
import { coloursFor } from "./art.ts";

/** A profile's or category's picture, in its group's colours. Decoration. */
export function Picture({
  art,
  group,
  turn,
  large,
}: {
  art: Print;
  group: string;
  turn?: number;
  large?: boolean;
}) {
  return (
    <span className="dc-picture" data-art={art}>
      <Art
        art={art}
        seed={art}
        colours={coloursFor(group)}
        turn={turn}
        small={!large}
      />
    </span>
  );
}
