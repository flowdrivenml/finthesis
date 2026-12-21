import type { Role } from "./definitions";

const paths: Record<Role, string> = {
  source: "M3 4h18v5H3z M5 10v10h14V10 M10 13h4",
  acquisition: "M12 3v12m-5-5 5 5 5-5 M4 16v5h16v-5",
  normalization: "M3 7h17l-4-4 M21 17H4l4 4",
  merge: "M4 3v3q0 6 8 6h8l-4-4m4 4-4 4 M4 21v-3q0-6 8-6",
  configuration: "M4 5h16 M4 12h16 M4 19h16 M8 3v4 M16 10v4 M10 17v4",
  verification: "M3 12l6 6L21 5",
  publication: "M5 3h10l4 4v14H5z M14 3v6h5 M9 13h6 M9 17h6",
  registry:
    "M4 6a8 3 0 1 0 16 0 8 3 0 1 0-16 0v12a8 3 0 0 0 16 0V6 M4 12a8 3 0 0 0 16 0",
  decision: "M12 2l10 10-10 10L2 12z M10 10a2 2 0 1 1 2 2v1m0 3h.1",
  optional: "M3 12h18 M12 3v18",
  failure: "M12 3l10 18H2z M12 9v5m0 3h.1",
  recovery: "M3 10a9 9 0 1 1 2 8 M3 4v6h6",
  research: "M4 3v17h17 M8 15l4-5 4 2 4-7",
  evidence: "M4 4h16v16H4z M8 9h8 M8 15h5",
  processing: "M4 5l7 7-7 7 M13 5l7 7-7 7",
  conversion: "M3 8h17l-4-4 M21 16H4l4 4",
};

export function Mark({ role }: { role: Role }) {
  return (
    <svg
      width="20"
      height="20"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={paths[role]} />
    </svg>
  );
}
