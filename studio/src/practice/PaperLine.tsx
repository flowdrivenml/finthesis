/** One quiet line in a paper: how much of it is already on the person's map. */
import { useQuery } from "@tanstack/react-query";
import { post } from "../api";
import { useChange, type Mentions } from "./model";
import { t } from "./texts";

export default function PaperLine({ id, text }: { id: string; text: string }) {
  const { data } = useQuery({
    queryKey: ["practice", "mentions", id],
    queryFn: () =>
      post<Mentions>("/practice/mentions", { text: text.slice(0, 20_000) }),
  });
  const hide = useChange(() => ["/practice/paper-line", { on: false }]);
  if (!data?.found) return null;
  return (
    <p className="muted row">
      <span>{t.paperLine(data.found, data.known, data.fading)}</span>
      <button onClick={() => hide.mutate()}>{t.hideLine}</button>
    </p>
  );
}
