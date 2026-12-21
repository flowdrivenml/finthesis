import { useMemo, useState } from "react";
import { getCoreRowModel, useReactTable } from "@tanstack/react-table";
import { utc } from "./time";
import type { Preview as Page } from "./model";
export default function Preview({ data }: { data: Page }) {
  const [raw, toggle] = useState(false);
  const columns = useMemo(
    () =>
      Object.keys(data.rows[0] ?? {}).map((id) => ({ id, accessorKey: id })),
    [data.rows],
  );
  const table = useReactTable({
    columns,
    data: data.rows,
    getCoreRowModel: getCoreRowModel(),
  });
  return (
    <div className="stack">
      <div className="between">
        <span className="muted">
          {data.rows.length} {data.unit} · at most 50 returned
          {data.limited
            ? " · scan limited to " + data.input_limit + " input rows"
            : ""}
        </span>
        <button aria-pressed={raw} onClick={() => toggle(!raw)}>
          Raw timestamps
        </button>
      </div>
      {data.rows.length ? (
        <div
          className="table-wrap preview"
          tabIndex={0}
          role="region"
          aria-label="Preview rows"
        >
          <table>
            <thead>
              <tr>
                {table.getFlatHeaders().map((h) => (
                  <th key={h.id}>{h.id}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {table.getRowModel().rows.map((row) => (
                <tr key={row.id}>
                  {row.getVisibleCells().map((cell) => {
                    const value = row.original[cell.column.id];
                    const content =
                      !raw && cell.column.id.endsWith("timestamp_ns") && value
                        ? utc(value)
                        : value;
                    return (
                      <td
                        key={cell.id}
                        title={value ?? undefined}
                        className="mono"
                      >
                        {content && content.length > 80 ? (
                          <details>
                            <summary>Inspect value</summary>
                            <pre>{content}</pre>
                          </details>
                        ) : (
                          (content ?? "—")
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p>No matching rows in this bounded scan.</p>
      )}
    </div>
  );
}
