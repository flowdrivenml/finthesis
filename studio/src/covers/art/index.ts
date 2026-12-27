/** Every cover drawing by name, and the colour sets they can be painted in.
 * The current black "Charts" covers stay in `../draw.ts`. */
import { random } from "../draw.ts";
import type { Drawing, Shape } from "./kit.ts";
import { market } from "./market.ts";
import { profiles } from "./profiles.ts";
import { landscape, rings, tiles } from "./styles.ts";
import { topics } from "./topics.ts";

export const prints = { ...market, ...profiles, ...topics };
export type Print = keyof typeof prints;
export const printNames = Object.keys(prints) as Print[];

/** Styles that draw from the name alone, whatever it says. */
export const patterns = { landscape, tiles, rings };
export type Pattern = keyof typeof patterns;
export const patternNames = Object.keys(patterns) as Pattern[];

export type Drawn = Print | Pattern;

/** Studio colours: six related sets that follow the light or dark theme. */
export const tones = [
  "mint",
  "blush",
  "sage",
  "mist",
  "pine",
  "stone",
] as const;
/** Optional bright colours, the same in both themes. */
export const brights = [
  "harbour",
  "citrus",
  "rose",
  "forest",
  "slate",
  "dusk",
] as const;
export type ColourSet = (typeof tones)[number] | (typeof brights)[number];

/** The Studio set a name gets when none is chosen. */
export const toneFor = (seed: string): ColourSet =>
  tones[Math.floor(random("tone" + seed)() * tones.length)];

const cache = new Map<string, Shape[]>();
const LIMIT = 600;

/** The same name always gives the same picture. */
export function drawArt(art: Drawn, seed: string, small = false): Shape[] {
  const key = art + "|" + small + "|" + seed;
  const known = cache.get(key);
  if (known) return known;
  const r = random(art + seed);
  const shapes =
    art === "rings"
      ? rings(r, !small)
      : art === "landscape" || art === "tiles"
        ? patterns[art](r)
        : (prints[art] as Drawing)(r);
  if (cache.size >= LIMIT) cache.delete(cache.keys().next().value!);
  cache.set(key, shapes);
  return shapes;
}
