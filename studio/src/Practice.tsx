/** A map of what you know, and a few questions a day. All on this computer. */
import { useQuery } from "@tanstack/react-query";
import { api, post, type Workspace } from "./api";
import Helper from "./practice/Helper";
import HelpersTab from "./practice/HelpersTab";
import Known from "./practice/Known";
import MyCards from "./practice/MyCards";
import Question from "./practice/Question";
import Subjects from "./practice/Subjects";
import {
  useChange,
  type Go,
  type Question as Asked,
  type Subjects as SubjectList,
  type Today,
} from "./practice/model";
import { kindName, t } from "./practice/texts";
import "./Practice.css";

export default function Practice({ navigate }: Workspace) {
  const params = new URLSearchParams(location.search);
  const tab = params.get("tab") ?? "today";
  const go: Go = (changes) => {
    const next = new URLSearchParams(location.search);
    for (const [key, value] of Object.entries(changes))
      if (value) next.set(key, value);
      else next.delete(key);
    navigate("/practice" + (next.size ? "?" + next : ""));
  };
  const card = params.get("card") ?? "";
  const of = params.get("of") ?? "";
  return (
    <div className="practice">
      <header className="between">
        <div>
          <h1>{t.title}</h1>
          <p className="muted">{t.lead}</p>
        </div>
        <nav className="row" aria-label={t.title}>
          {Object.entries(t.tabs).map(([id, name]) => (
            <button
              key={id}
              aria-pressed={tab === id}
              onClick={() =>
                go({
                  tab: id === "today" ? "" : id,
                  card: "",
                  of: "",
                  from: "",
                })
              }
            >
              {name}
            </button>
          ))}
        </nav>
      </header>
      {tab === "known" ? (
        <Known go={go} chosen={params.get("idea") ?? ""} />
      ) : tab === "subjects" ? (
        <Subjects go={go} />
      ) : tab === "mine" ? (
        <MyCards go={go} />
      ) : tab === "helpers" ? (
        <HelpersTab />
      ) : card || of ? (
        <AskedNow
          card={card}
          idea={of}
          back={() =>
            go({ tab: params.get("from") ?? "", card: "", of: "", from: "" })
          }
        />
      ) : (
        <TodayView />
      )}
    </div>
  );
}

function useSubjectNames() {
  const { data } = useQuery({
    queryKey: ["practice", "subjects"],
    queryFn: ({ signal }) => api<SubjectList>("/practice/subjects", signal),
  });
  return (id: string) => data?.subjects.find((s) => s.id === id)?.name ?? "";
}

function AskedNow({
  card,
  idea,
  back,
}: {
  card: string;
  idea: string;
  back: () => void;
}) {
  const subject = useSubjectNames();
  const asked = useQuery({
    queryKey: ["practice", "ask", card, idea],
    queryFn: () => post<Asked>("/practice/ask", { card, idea }),
    staleTime: Infinity,
    gcTime: 0,
  });
  return (
    <div className="pr-single">
      <button onClick={back}>{t.back}</button>
      {asked.error && <p role="alert">{asked.error.message}</p>}
      {asked.data && (
        <Question
          key={asked.data.card + asked.data.turn}
          question={asked.data}
          place={t.askedNow}
          subject={subject(asked.data.subject)}
          rated={back}
        />
      )}
    </div>
  );
}

function TodayView() {
  const subject = useSubjectNames();
  const today = useQuery({
    queryKey: ["practice", "today"],
    queryFn: ({ signal }) => api<Today>("/practice/today", signal),
  });
  const undo = useChange(() => ["/practice/undo"]);
  const hand = useChange((on: boolean) => ["/practice/hand", { on }]);
  const data = today.data;
  if (today.error) return <p role="alert">{today.error.message}</p>;
  if (!data) return <p role="status">{t.loading}</p>;
  const { items, question } = data;
  const at = items.findIndex((item) => item.card === question?.card);
  const done = items.filter((item) => item.done);
  return (
    <div className="pr-columns">
      {question ? (
        <Question
          key={question.card + question.turn}
          question={question}
          place={t.nr(at + 1, items.length)}
          subject={subject(question.subject)}
          rated={() => {}}
        />
      ) : (
        <section className="panel pr-question">
          <h2>{items.length ? t.finished : t.nothing}</h2>
          <p>
            {items.length
              ? t.summary(
                  done.filter((item) => item.rating !== "forgot").length,
                  items.length,
                )
              : t.nothingMore}
          </p>
          <ul className="pr-results">
            {done.map((item) => (
              <li key={item.card} className="between">
                <span>{item.name}</span>
                <span
                  className={
                    item.rating === "forgot" ? "pr-learning" : "pr-known"
                  }
                >
                  {t.returnsOn(item.days)}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
      <aside className="stack">
        {items.length > 0 && (
          <section className="panel pad">
            <h3>{t.today}</h3>
            <ol className="pr-plan">
              {items.map((item, index) => (
                <li
                  key={item.card}
                  className={"between" + (index === at ? "" : " muted")}
                  aria-current={index === at ? "step" : undefined}
                >
                  <span>{kindName[item.kind]}</span>
                  <span>{item.done ? t.done : index === at ? t.now : ""}</span>
                </li>
              ))}
            </ol>
            {data.can_undo && (
              <button disabled={undo.isPending} onClick={() => undo.mutate()}>
                {t.undo}
              </button>
            )}
          </section>
        )}
        <section className="panel pad">
          <h3>{t.byHand}</h3>
          <p>{data.hand.task}</p>
          <button
            aria-pressed={data.hand.done}
            onClick={() => hand.mutate(!data.hand.done)}
          >
            {data.hand.done ? t.didItDone : t.didIt}
          </button>
          <Helper actions={["byhand"]} />
          {(hand.error || undo.error) && (
            <p role="alert">{(hand.error ?? undo.error)!.message}</p>
          )}
        </section>
      </aside>
    </div>
  );
}
