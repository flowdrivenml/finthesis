import type { Project } from "../api";
import { LabStatus, useLab } from "../lab";
import { editorFor } from "../notebooks";

/** Opens one imported notebook in its editor. Nothing runs until you run it. */
export function OpenNotebook({
  project,
  path,
}: {
  project: Project;
  path: string;
}) {
  const editor = editorFor(path);
  const file = "source/" + path;
  const lab = useLab(
    project.id,
    editor,
    editor === "marimo" ? file : undefined,
  );
  return (
    <div className="stack">
      <div className="row">
        <button
          className="primary"
          disabled={lab.busy}
          onClick={() => lab.launch.mutate(file)}
        >
          Open in {editor === "marimo" ? "marimo" : "JupyterLab"}
        </button>
        <span className="muted">Cells run only when you run them.</span>
      </div>
      {(lab.error || lab.state === "ready" || lab.state === "failed") && (
        <LabStatus lab={lab} />
      )}
    </div>
  );
}
