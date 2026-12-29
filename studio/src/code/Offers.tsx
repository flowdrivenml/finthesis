import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post } from "../api";
import { DataPicker } from "./DataPicker";
import { languageName, type Language, type Schema } from "./types";

/** Folders that are programs already. Nothing is written without a yes. */
export function Offers({
  project,
  offers,
  made,
}: {
  project: string;
  offers: Schema["OfferInfo"][];
  made: (id: string) => void;
}) {
  const [open, setOpen] = useState("");
  const [data, setData] = useState<string[]>([]);
  const client = useQueryClient();
  const offered = useQuery({
    queryKey: ["programs", "new"],
    queryFn: ({ signal }) => api<Schema["NewCode"]>("/programs/new", signal),
    enabled: !!open,
  });
  const add = useMutation({
    mutationFn: (folder: string) =>
      post<Schema["Made"]>("/projects/" + project + "/programs/add", {
        folder,
        data,
      }),
    async onSuccess(result) {
      await client.invalidateQueries({ queryKey: ["programs", project] });
      setOpen("");
      made(result.id);
    },
  });
  if (!offers.length) return null;
  return (
    <ul className="pj-lines">
      {offers.map((offer) => (
        <li key={offer.id} className="code-offer">
          <span>
            <span className="mono">{offer.id}</span> looks like a{" "}
            {languageName[offer.language]} program.
          </span>
          {open !== offer.id ? (
            <button
              onClick={() => {
                setOpen(offer.id);
                setData([]);
                add.reset();
              }}
            >
              Add this as a program?
            </button>
          ) : (
            <div className="code-adding">
              <p>
                Only a file named <span className="mono">finthesis.toml</span>{" "}
                is added to this folder. Nothing else in it changes, and nothing
                runs.
              </p>
              {offered.data && (
                <DataPicker
                  data={offered.data.data}
                  language={offer.language as Language}
                  chosen={data}
                  choose={setData}
                />
              )}
              {add.error && <p role="alert">{add.error.message}</p>}
              <div className="row">
                <button
                  className="primary"
                  disabled={add.isPending}
                  onClick={() => add.mutate(offer.id)}
                >
                  Yes, add finthesis.toml
                </button>
                <button onClick={() => setOpen("")}>No</button>
              </div>
            </div>
          )}
        </li>
      ))}
    </ul>
  );
}
