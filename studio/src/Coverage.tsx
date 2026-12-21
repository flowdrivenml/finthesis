import { useEffect, useRef, useState } from "react";
import { init, use } from "echarts/core";
import { ScatterChart } from "echarts/charts";
import { GridComponent } from "echarts/components";
import { SVGRenderer } from "echarts/renderers";
import type { Bounds, Detail } from "./model";
import { asNs, interval, utc } from "./time";
use([ScatterChart, GridComponent, SVGRenderer]);
export default function Coverage({
  detail,
  applied,
  apply,
}: {
  detail: Detail;
  applied: Bounds;
  apply: (value: Bounds) => void;
}) {
  const [a, start] = useState(applied.start ?? ""),
    [b, end] = useState(applied.end ?? "");
  const [clock, setClock] = useState(applied.time_field);
  const [error, warn] = useState("");
  const ref = useRef<HTMLDivElement>(null);
  const tracks = [
    {
      name: "Requested",
      a: detail.requested_start_ns,
      b: detail.requested_end_ns,
      color: "--gold",
    },
    {
      name: "Recorded",
      a: detail.row.start,
      b: detail.row.finish,
      color: "--muted",
    },
    ...detail.streams.slice(0, 8).map((s) => ({
      name: s.kind + " · " + (s.symbol ?? s.exchange),
      a: s.start,
      b: s.finish,
      color: s.kind === "depth" ? "--violet" : "--cyan",
    })),
  ];
  const values = tracks
    .flatMap((t) => [t.a, t.b])
    .filter((v): v is string => !!v)
    .map((v) => BigInt(v));
  const min = values.reduce((x, y) => (x < y ? x : y), values[0] ?? 0n);
  const max = values.reduce((x, y) => (x > y ? x : y), min) + 1n;
  const offset = (v: string) =>
    Number(((BigInt(v) - min) * 10000n) / (max - min));
  const from = (v: string) => String(min + (BigInt(v) * (max - min)) / 10000n);
  function handle(value: string, fallback: number) {
    try {
      const stamp = asNs(value);
      return stamp ? Math.min(10000, Math.max(0, offset(stamp))) : fallback;
    } catch {
      return fallback;
    }
  }
  const left = handle(a, 0),
    right = handle(b, 10000);
  useEffect(() => {
    if (!ref.current) return;
    const chart = init(ref.current, undefined, { renderer: "svg" });
    function render() {
      const css = getComputedStyle(document.documentElement);
      chart.setOption({
        animation: false,
        grid: { top: 8, bottom: 9, left: 130, right: 14 },
        xAxis: {
          type: "value",
          min: 0,
          max: 10000,
          axisLabel: { show: false },
          splitLine: { lineStyle: { color: css.getPropertyValue("--line") } },
        },
        yAxis: {
          inverse: true,
          type: "category",
          data: tracks.map((t) => t.name),
          axisLabel: {
            color: css.getPropertyValue("--text"),
            width: 110,
            overflow: "truncate",
          },
          axisTick: { show: false },
          axisLine: { show: false },
          splitLine: {
            show: true,
            lineStyle: { color: css.getPropertyValue("--line") },
          },
        },
        series: [
          {
            type: "scatter",
            symbolSize: 9,
            itemStyle: { opacity: 1 },
            data: tracks.flatMap((t, i) =>
              [t.a, t.b].flatMap((n, index) =>
                n
                  ? [
                      {
                        value: [offset(n), i],
                        symbol: index ? "diamond" : "circle",
                        itemStyle: { color: css.getPropertyValue(t.color) },
                      },
                    ]
                  : [],
              ),
            ),
          },
        ],
      });
    }
    render();
    const resize = new ResizeObserver(() => chart.resize());
    resize.observe(ref.current);
    const theme = new MutationObserver(render);
    theme.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["data-theme"],
    });
    return () => {
      resize.disconnect();
      theme.disconnect();
      chart.dispose();
    };
  }, [detail]);
  return (
    <section className="panel pad coverage">
      <div className="between">
        <h2>
          Time coverage <span className="muted text-sm">UTC</span>
        </h2>
        <span className="muted text-sm">
          ● Start　◆ End　·　Internal gaps unknown
        </span>
      </div>
      <div className="relative">
        <div aria-hidden="true" className="range-track">
          <div
            style={{
              marginLeft: left / 100 + "%",
              width: Math.max(0, right - left) / 100 + "%",
            }}
          />
        </div>
        <div
          ref={ref}
          aria-hidden="true"
          className="plot"
          style={{ height: tracks.length * 30 + 16 }}
        />
      </div>
      {!!values.length && (
        <div className="brush">
          {[a, b].map((v, i) => (
            <input
              key={i}
              type="range"
              min="0"
              max="10000"
              aria-label={i ? "Brush end" : "Brush start"}
              value={handle(v, i ? 10000 : 0)}
              onChange={(e) => (i ? end : start)(from(e.target.value))}
            />
          ))}
        </div>
      )}
      {!!values.length && (
        <div className="between mono text-xs">
          <span>{utc(String(min))}</span>
          <span>{utc(String(max))}</span>
        </div>
      )}
      <details>
        <summary>Exact endpoints · no continuous coverage implied</summary>
        {tracks.map((t, i) => (
          <div key={i} className="between">
            <span style={{ color: "var(" + t.color + ")" }}>{t.name}</span>
            <span className="mono">
              {utc(t.a)} → {utc(t.b)}
            </span>
          </div>
        ))}
      </details>
      <form
        className="row"
        onSubmit={(e) => {
          e.preventDefault();
          try {
            apply({ ...interval(a, b), time_field: clock });
            warn("");
          } catch (err) {
            warn(String(err));
          }
        }}
      >
        <label>
          Clock
          <select
            value={clock}
            onChange={(e) => setClock(e.target.value as Bounds["time_field"])}
          >
            <option value="event_timestamp_ns">Event</option>
            <option value="system_timestamp_ns">System</option>
          </select>
        </label>
        <label>
          Start · inclusive
          <input
            value={a}
            onChange={(e) => start(e.target.value)}
            placeholder="UTC or nanoseconds"
          />
        </label>
        <label>
          End · exclusive
          <input
            value={b}
            onChange={(e) => end(e.target.value)}
            placeholder="UTC or nanoseconds"
          />
        </label>
        <button>Apply to selection</button>
      </form>
      {error && <p role="alert">{error}</p>}
      <p className="muted text-sm mt-2">
        Applied · {applied.time_field} ·{" "}
        {applied.start ? utc(applied.start) : "Unbounded"} →{" "}
        {applied.end ? utc(applied.end) : "Unbounded"}
      </p>
    </section>
  );
}
