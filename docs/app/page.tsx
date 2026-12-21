import Link from "next/link";
import { Brand, repository } from "@/lib/layout.shared";
import Tools from "@/components/tools";

const stages = [
  [
    "Acquire",
    "Retrieve exchange archives or register external recordings.",
    "workflows/acquisition",
  ],
  [
    "Normalize",
    "Map source fields to trades and order book updates.",
    "workflows/normalization",
  ],
  [
    "Merge",
    "Order events and optionally convert quote currencies.",
    "workflows/merge",
  ],
  [
    "Investigate",
    "Inspect Parquet datasets with Python, Arrow and Polars.",
    "research",
  ],
];
export default function Home() {
  return (
    <main className="home">
      <nav>
        <Link href="/">
          <Brand />
        </Link>
        <Link href="/getting-started/installation">Installation</Link>
        <Link href="/introduction">Documentation</Link>
        <a href={repository}>GitHub ↗</a>
        <Tools />
      </nav>
      <section className="hero" id="using-marketforge">
        <div>
          <p className="kicker">Quantitative research</p>
          <h1>
            Every thesis
            <br /> begins with <em>data.</em>
          </h1>
          <p>
            FinThesis turns historical market data into reproducible datasets
            for research. Trace each observation from its source archive to your
            notebook.
          </p>
          <div className="actions" id="get-your-first-dataset">
            <Link href="/getting-started">
              Get started <span>→</span>
            </Link>
            <Link href="/introduction">Read the documentation</Link>
          </div>
        </div>
        <div className="portrait">
          <img
            src="/finthesis/assets/branding/FinThesis-transparent.png"
            alt="Marble philosopher in profile"
          />
        </div>
      </section>
      <section className="workflow" id="explore-marketforge">
        <h2>From archive to analysis</h2>
        <ol>
          {stages.map(([title, text, path], index) => (
            <li key={path}>
              <Link href={"/" + path}>
                <span>0{index + 1}</span>
                <h3>{title} ↗</h3>
                <p>{text}</p>
              </Link>
            </li>
          ))}
        </ol>
      </section>
    </main>
  );
}
