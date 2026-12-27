import { api, post } from "../api";
import type { Job } from "./importing.ts";

/** Start a job and wait for it, so a button can show how it went. */
export async function job(
  path: string,
  body: unknown,
  step: (step: string, id: string) => void,
) {
  let current = await post<Job>(path, body);
  while (current.status === "running") {
    step(current.step, current.id);
    await new Promise((done) => setTimeout(done, 500));
    current = await api<Job>("/imports/" + current.id);
  }
  if (current.status !== "complete") throw new Error(current.message);
}
