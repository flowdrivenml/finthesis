import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import type { components } from "../schema";

/** The quiet number beside Practice: questions left today. It can be turned off. */
export default function PracticeCount() {
  const { data } = useQuery({
    queryKey: ["practice", "waiting"],
    queryFn: ({ signal }) =>
      api<components["schemas"]["PracticeWaiting"]>(
        "/practice/waiting",
        signal,
      ),
  });
  return data?.waiting ? (
    <small className="muted" style={{ marginLeft: "auto" }} aria-hidden="true">
      {data.waiting}
    </small>
  ) : null;
}
