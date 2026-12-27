import type { components } from "./schema";
export type PageProps = {
  page: string;
  project: string;
  navigate: (path: string) => void;
};
export type Context = components["schemas"]["Context"];
export type Project = components["schemas"]["Project"];
export type Workspace = PageProps & {
  context: Context;
  projects: Project[];
  select: (id: string) => void;
};

export const CONFLICT = "finthesis:conflict";
export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export async function request<T>(path: string, init: RequestInit): Promise<T> {
  const response = await fetch("/api/v1" + path, {
    ...init,
    cache: "no-store",
    redirect: "error",
  });
  if (!response.ok) {
    const problem = await response.json().catch(() => null);
    // The shell asks what is wrong with the database, and says it once.
    if (response.status === 409)
      globalThis.dispatchEvent?.(new Event(CONFLICT));
    throw new ApiError(
      typeof problem?.detail === "string"
        ? problem.detail
        : "Request failed (" +
            response.status +
            "). Check your selection and retry.",
      response.status,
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
