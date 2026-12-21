import Link from "next/link";
import { Brand, repository } from "@/lib/layout.shared";
import { sharing } from "@/lib/metadata";
import { Mark } from "@/components/diagrams/mark";
import Tools from "@/components/tools";
import { Demonstration } from "@/components/demonstration";
import { Example } from "@/components/example";

export const metadata = sharing(
  "FinThesis · Every thesis begins with data.",
  "Process historical trades and Level 2 order book updates locally in Rust. Inspect reproducible Parquet datasets with Python, Apache Arrow and Polars.",
);

const stages = [
  [
    "acquisition",
    "Acquire",
    "Verify exchange archives or register your own recordings.",
    "workflows/acquisition",
  ],
  [
    "normalization",
    "Normalize",
    "Check sequence gaps and map trades and depth to canonical events.",
    "workflows/normalization",
  ],
  [
    "merge",
    "Merge",
    "Preserve stream dependencies and trace each event to its inputs.",
    "workflows/merge",
  ],
  [
    "research",
    "Investigate",
    "Trace a result to its inputs and query the events in Python.",
    "research",
  ],
] as const;

// Captured from docs/content/examples/notebooks/dataset_fixtures.py. Store
// timestamps as strings because nanoseconds exceed JS integer precision.
const events = [
  ["1793059200000000001", "binance", "ETHUSDT", "0"],
  ["1793059200000000002", "okx", "BTC-USDT-SWAP", "1"],
  ["1793059200000000003", "binance", "ETHUSDT", "0"],
];
const query = `from pathlib import Path
from tempfile import TemporaryDirectory
from dataset_fixtures import build
from forge.datasets import MarketData

with TemporaryDirectory() as tmp:
    root = Path(tmp)
    build(root)
    catalog = MarketData(data_root=root).discover(scope="committed")
    merged = catalog.find(operation="merge").one()
    columns = ["event_timestamp_ns", "exchange", "symbol", "event_kind"]
    print(merged.scan(columns=columns).limit(3).collect())`;

function Projection({
  label,
  fields,
  rows,
}: {
  label: string;
  fields: string[];
  rows: string[][];
}) {
  return (
    <div className="table-scroll" tabIndex={0} role="region" aria-label={label}>
      <table>
        <thead>
          <tr>
            {fields.map((field) => (
              <th key={field} scope="col">
                {field}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row[0]}>
              {row.map((value, i) => (
                <td key={fields[i]}>{value}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Sample() {
  return (
    <section className="demo" aria-label="Notebook demonstration">
      <div className="demo-heading">
        <div>
          <p className="kicker">Synthetic data · Notebook example</p>
          <h2>Two streams, three events</h2>
        </div>
        <Link href="/research/notebooks/#try-synthetic-data">
          Reproduce in Jupyter →
        </Link>
      </div>
      <Demonstration
        views={[
          {
            label: "Normalized inputs",
            content: (
              <>
                <Projection
                  label="Selected columns from two synthetic files"
                  fields={[
                    "event_timestamp_ns",
                    "symbol",
                    "side",
                    "quantity_base",
                  ]}
                  rows={[
                    [events[0][0], events[0][2], "buy", "0.125"],
                    [events[2][0], events[2][2], "buy", "0.125"],
                    [events[1][0], events[1][2], "bid", "1"],
                  ]}
                />
                <div>
                  <h3>Separate trade and depth files</h3>
                  <p>
                    Two Binance trades each record a purchase of 0.125 ETH. A
                    separate OKX file records a bid for 1 BTC. The notebook
                    fixture builds both files locally. These rows come from the
                    fixture, independent of the Bybit example.
                  </p>
                </div>
              </>
            ),
          },
          {
            label: "Merged timeline",
            content: (
              <>
                <Projection
                  label="Merged events and provenance"
                  fields={[
                    "event_timestamp_ns",
                    "dataset_id",
                    "event_ordinal",
                    "event_kind",
                  ]}
                  rows={events.map(([time, , , kind], i) => [
                    time,
                    kind === "0" ? "101" : "102",
                    i === 2 ? "2" : "1",
                    kind,
                  ])}
                />
                <div>
                  <h3>Keep the source of each event</h3>
                  <p>
                    The depth event from dataset <code>102</code> falls between
                    the two trades from <code>101</code>. Event times are
                    nanoseconds since the Unix epoch. The ordinal gives the
                    event’s position within its source in this example.
                  </p>
                </div>
              </>
            ),
          },
          {
            label: "Python query",
            content: (
              <>
                <Example language="python" source={query} meta="{10-12}" />
                <div>
                  <h3>Read four columns</h3>
                  <p>
                    Use the{" "}
                    <Link href="/research/getting-started">
                      Lab environment
                    </Link>{" "}
                    in the directory containing{" "}
                    <a
                      href="/finthesis/examples/notebooks/dataset_fixtures.py"
                      download
                    >
                      dataset_fixtures.py
                    </a>
                    . The scan reads event identities into Polars and leaves the
                    nested payloads in Parquet.
                  </p>
                </div>
              </>
            ),
          },
          {
            label: "Result",
            content: (
              <>
                <Projection
                  label="Polars result"
                  fields={[
                    "event_timestamp_ns",
                    "exchange",
                    "symbol",
                    "event_kind",
                  ]}
                  rows={events}
                />
                <div>
                  <h3>Read the event type</h3>
                  <p>
                    The projected <code>event_kind</code> column is an unsigned
                    byte. A trade is <code>0</code> and a depth event is{" "}
                    <code>1</code>. The symbols retain each exchange’s spelling.
                    See the{" "}
                    <Link href="/reference/data-formats/publication-merge">
                      merged schema
                    </Link>
                    .
                  </p>
                </div>
              </>
            ),
          },
        ]}
      />
    </section>
  );
}

export default function Home() {
  return (
    <main className="home">
      <nav aria-label="Main">
        <Link href="/">
          <Brand />
        </Link>
        <Link href="/getting-started/installation">Installation</Link>
        <Link href="/introduction">Documentation</Link>
        <a href={repository}>GitHub ↗</a>
        <Tools />
      </nav>
      <section className="hero" id="using-finthesis">
        <div className="hero-copy" id="using-marketforge">
          <p className="kicker">Quantitative research</p>
          <h1>
            Every thesis <br />
            begins with <em>data.</em>
          </h1>
          <p>
            Turn historical trades and Level 2 order book updates into
            reproducible Parquet datasets. Process them locally in Rust and
            explore them with Python, Apache Arrow and Polars.
          </p>
          <div className="actions" id="get-your-first-dataset">
            <Link href="/workflows/explorer">
              Explore interactive workflows <span>→</span>
            </Link>
            <Link href="/getting-started/quickstart">
              Run the Bybit example
            </Link>
          </div>
          <div className="more">
            <Link href="/research/notebooks/#try-synthetic-data">
              Try synthetic data
            </Link>
            <Link href="/workflows/studio">FinThesis Studio</Link>
            <Link href="/examples/bring-your-own-data">
              Bring your own data
            </Link>
            <Link href="/getting-started">Get started</Link>
          </div>
        </div>
        <div className="portrait">
          <img
            width="1100"
            height="887"
            fetchPriority="high"
            src="/finthesis/assets/branding/portrait.webp"
            srcSet="/finthesis/assets/branding/portrait-small.webp 550w, /finthesis/assets/branding/portrait.webp 1100w"
            sizes="(max-width:760px) 90vw, (max-width:1250px) 55vw, 680px"
            alt="Marble philosopher in profile"
          />
        </div>
      </section>
      <section className="workflow" id="explore-finthesis">
        <h2 id="explore-marketforge">Ways to work with historical data</h2>
        <ul>
          {stages.map(([role, title, text, path]) => (
            <li key={path} data-role={role}>
              <Link href={"/" + path}>
                <span>
                  <Mark role={role} />
                </span>
                <h3>{title}</h3>
                <p>{text}</p>
              </Link>
              {role === "merge" && (
                <Link className="optional" href="/workflows/conversion">
                  Convert quote values →
                </Link>
              )}
            </li>
          ))}
        </ul>
      </section>
      <Sample />
      <footer>
        <Link href="/introduction">Browse documentation →</Link>
        <Link href="/reference/acquisition-sources">Supported data</Link>
        <a href={repository + "/blob/main/ROADMAP.md"}>Roadmap</a>
        <a href={repository + "/blob/main/CONTRIBUTING.md"}>Contribute</a>
      </footer>
    </main>
  );
}
