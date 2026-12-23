import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FolderPlus } from "lucide-react";
import { post, type Project, type Workspace } from "./api";
import { EnvironmentSelect } from "./Environments";
import { projectNamePattern, storedName } from "./names";
import { ProjectDashboard } from "./projects/ProjectDashboard";
import { ProjectsPage } from "./projects/ProjectsPage";
import "./projects/Projects.css";

export function NewProject({ created }: { created: (id: string) => void }) {
  const client = useQueryClient();
  const [name, setName] = useState("");
  const [environment, setEnvironment] = useState("standard");
  const task = useMutation({
    mutationFn: () =>
      post<Project>("/projects", { name: storedName(name), environment }),
    async onSuccess(p) {
      await client.invalidateQueries({ queryKey: ["projects"] });
      setName("");
      created(p.id);
    },
  });
  return (
    <form
      className="row"
      onSubmit={(e) => {
        e.preventDefault();
        task.mutate();
      }}
    >
      <input
        className="flex-1"
        required
        aria-label="Project name"
        placeholder="Project name"
        value={name}
        pattern={projectNamePattern}
        title="Letters, digits, spaces, underscores and hyphens"
        onChange={(e) => setName(e.target.value)}
      />
      {storedName(name) !== name && storedName(name) && (
        <small className="muted">
          Will be created as <code>{storedName(name)}</code>
        </small>
      )}
      <EnvironmentSelect
        value={environment}
        label="Project Python"
        onChange={setEnvironment}
      />
      <button disabled={task.isPending || !name}>
        <FolderPlus />
        Create project
      </button>
      {task.error && <p role="alert">{task.error.message}</p>}
    </form>
  );
}

export default function Projects(workspace: Workspace) {
  const { projects, select } = workspace;
  const route = location.pathname.split("/")[2];
  const active = projects.find((p) => p.id === route);
  const id = active?.id;
  useEffect(() => {
    if (id) select(id);
  }, [id, select]);
  if (!route) return <ProjectsPage workspace={workspace} />;
  return active ? (
    <ProjectDashboard
      key={active.id + location.search}
      project={active}
      workspace={workspace}
    />
  ) : (
    <p className="panel pad">The selected project is unavailable.</p>
  );
}
