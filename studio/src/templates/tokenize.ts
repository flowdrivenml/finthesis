/** A small display-only tokenizer. Its tokens always join back to the input. */
export type Language = "python" | "json" | "text";
type Token = [kind: string, text: string];

const PYTHON =
  /(#[^\n]*)|((?:[rRbBfFuU]{0,2})(?:"""[\s\S]*?(?:"""|$)|'''[\s\S]*?(?:'''|$)|"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?))|(^[ \t]*@[\w.]+)|\b(False|None|True|and|as|assert|async|await|break|class|continue|def|del|elif|else|except|finally|for|from|global|if|import|in|is|lambda|match|nonlocal|not|or|pass|raise|return|try|while|with|yield)\b|\b(0[xXoObB][\da-fA-F_]+|\d[\d_]*(?:\.[\d_]*)?(?:[eE][+-]?\d+)?)\b|\b([A-Z][A-Za-z0-9]*[a-z][A-Za-z0-9]*)\b|\b([A-Za-z_]\w*)(?=\()/gm;
const PYTHON_KINDS = [
  "comment",
  "string",
  "decorator",
  "keyword",
  "number",
  "class",
  "function",
];
const JSON_RE =
  /("(?:\\.|[^"\\\n])*")(?=\s*:)|("(?:\\.|[^"\\\n])*")|\b(true|false|null)\b|(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)/g;
const JSON_KINDS = ["function", "string", "keyword", "number"];

export function tokenize(code: string, language: Language): Token[] {
  if (language === "text") return [["", code]];
  const pattern = language === "json" ? JSON_RE : PYTHON;
  const kinds = language === "json" ? JSON_KINDS : PYTHON_KINDS;
  const tokens: Token[] = [];
  let last = 0;
  for (const match of code.matchAll(pattern)) {
    if (match.index > last) tokens.push(["", code.slice(last, match.index)]);
    const group = match.slice(1).findIndex((part) => part !== undefined);
    tokens.push([kinds[group] ?? "", match[0]]);
    last = match.index + match[0].length;
  }
  if (last < code.length) tokens.push(["", code.slice(last)]);
  return tokens;
}
