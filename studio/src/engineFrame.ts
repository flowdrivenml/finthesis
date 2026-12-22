export type FrameCell = {
  symbol: string | null;
  fg: string;
  bg: string;
  modifier: string;
  skip?: boolean;
};

export type EngineFrame = {
  version: 1;
  engine: number;
  width: number;
  height: number;
  palette: FrameCell[];
  indices: number[];
};

const NAMED: Record<string, string> = {
  Reset: "inherit",
  Black: "#1a1a1a",
  Red: "#e06c75",
  Green: "#98c379",
  Yellow: "#e5c07b",
  Blue: "#61afef",
  Magenta: "#c678dd",
  Cyan: "#56b6c2",
  Gray: "#abb2bf",
  DarkGray: "#5c6370",
  LightRed: "#ff7a93",
  LightGreen: "#a8e6a1",
  LightYellow: "#ffe9a8",
  LightBlue: "#7ec8ff",
  LightMagenta: "#e0aaff",
  LightCyan: "#8be9fd",
  White: "#e8e2d6",
};

export function colorCss(value: string): string {
  if (value in NAMED) return NAMED[value];
  if (/^#[0-9a-fA-F]{6}$/.test(value)) return value;
  if (/^\d+$/.test(value)) return NAMED.Gray;
  return "inherit";
}

export function parseFrame(raw: unknown): EngineFrame | null {
  if (!raw || typeof raw !== "object") return null;
  const data = raw as Record<string, unknown>;
  if (data.version !== 1) return null;
  const { width, height, palette, indices } = data;
  if (
    typeof width !== "number" ||
    typeof height !== "number" ||
    width < 1 ||
    width > 240 ||
    height < 1 ||
    height > 80 ||
    !Array.isArray(palette) ||
    !Array.isArray(indices) ||
    indices.length !== width * height ||
    indices.some(
      (i) => typeof i !== "number" || i < 0 || i >= palette.length,
    ) ||
    palette.some((cell) => {
      if (!cell || typeof cell !== "object") return true;
      const symbol = (cell as FrameCell).symbol;
      if (symbol === null) return false;
      if (typeof symbol !== "string" || symbol.length > 64) return true;
      return [...symbol].some(
        (c) =>
          c.codePointAt(0)! < 32 ||
          (c >= "\u202a" && c <= "\u202e") ||
          (c >= "\u2066" && c <= "\u2069"),
      );
    })
  )
    return null;
  return data as unknown as EngineFrame;
}
