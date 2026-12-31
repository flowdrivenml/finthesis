/** The choice of the Standard format, and what to do when its program is not here. */
import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import type { components } from "./schema";
import "./StandardFormat.css";

type Program = components["schemas"]["AdapterProgram"];
export type Format = "original" | "standard";

export const formatNames: Record<Format, string> = {
  original: "Original",
  standard: "Original and Standard format",
};

export function useProgram(enabled = true) {
  return useQuery({
    queryKey: ["adapters-program"],
    queryFn: ({ signal }) => api<Program>("/adapters/program", signal),
    enabled,
  });
}

/** How to get the program. Everything else works without it. */
export function BuildSteps({ program }: { program: Program }) {
  return program.source ? (
    <>
      <p>
        {program.state === "old"
          ? "It is on this computer, but older than this FinThesis needs. Get its newest source and build it again, with "
          : "Its source is beside FinThesis. Build it once, with "}
        <a href="https://rustup.rs" target="_blank" rel="noreferrer">
          Rust
        </a>{" "}
        installed, then reload this page. Run this in the FinThesis folder:
      </p>
      <code className="sf-build">{program.build}</code>
    </>
  ) : (
    <p>
      {program.state === "old"
        ? "The one on this computer is older than this FinThesis needs. "
        : ""}
      It has not been published, so there is nothing to download. If you have
      its source, put the folder beside the FinThesis folder and reload this
      page. If you have the built program, start Studio with{" "}
      <code>FINTHESIS_ADAPTERS</code> set to its path.
    </p>
  );
}

export function NeedsProgram() {
  const { data } = useProgram();
  if (!data || data.state === "ready") return null;
  return (
    <details className="sf-needs">
      <summary>The Standard format needs a small program</summary>
      <p>
        It is called <code>finthesis-adapters</code>. The original works without
        it, and you can make the Standard format later.
      </p>
      <BuildSteps program={data} />
    </details>
  );
}
