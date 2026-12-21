export type PageProps = {
  page: string;
  project: string;
  navigate: (path: string) => void;
};
export type Context = {
  environment: "production" | "testing";
  registry: string | null;
  version: string;
  browser: boolean;
};
export type Project = { id: string; name: string; notebooks: string[] };
export type Workspace = PageProps & {
  context: Context;
  projects: Project[];
  select: (id: string) => void;
};

async function request<T>(path: string, init: RequestInit): Promise<T> {
  const response = await fetch("/api/v1" + path, {
    ...init,
    cache: "no-store",
    redirect: "error",
  });
  if (!response.ok) {
    const problem = await response.json().catch(() => null);
    throw new Error(
      typeof problem?.detail === "string"
        ? problem.detail
        : "Request failed (" +
            response.status +
            "). Check your selection and retry.",
    );
  }
  return response.status === 204 ? (undefined as T) : response.json();
}
export const api = <T>(path: string, signal?: AbortSignal) =>
  request<T>(path, { signal });
export const post = <T>(path: string, body: unknown = {}) =>
  request<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-FinThesis": "studio" },
    body: JSON.stringify(body),
  });
