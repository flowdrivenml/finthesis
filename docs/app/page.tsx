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

const research = [
  [
    "Project",
    "bash",
    "ft research init liquidity\nft research notebook liquidity analysis --editor marimo\nft research open liquidity --notebook analysis.py",
    "Keep each investigation together",
    "Start a local project with a notebook. Studio also lets you choose a template, an isolated Python environment and an initial dataset.",
    "/workflows/studio",
  ],
  [
    "Plan",
    "python",
    "from forge.workflows import Workflows\n\nft = Workflows.open()\nrecipe = ft.load('pipeline', 'bybit_quickstart')\nplan = await recipe.plan()\nprint(plan.status, plan.blockers)",
    "Review the Bybit request",
    "Check the plan before requesting any downloads. Running the recipe can fetch missing market information and resolve historical specifications for the requested archives.",
    "/getting-started/quickstart",
  ],
  [
    "Discover",
    "python",
    "from forge.datasets import MarketData\n\nmarket = MarketData()\nmatches = market.discover(metadata_only=True).find(\n    operation='merge', exchange='bybit', symbol='BTCUSDT'\n)\nprint(matches.summary())",
    "Find a publication",
    "After a successful run, compare the market and manifest path with the merged publication you selected in Studio.",
    "/research/discovery",
  ],
  [
    "Inspect",
    "python",
    "((rows,),) = research_inputs\nprint(rows.request)\nprint(rows.head(3))",
    "Inspect a reviewed stream",
    "In Datasets, select one stream from one file. Choose Use in Research and open a Jupyter notebook. Run its setup first to reopen the exact selection, then preview three rows.",
    "/research/reviewed-selection",
  ],
] as const;

function ResearchExample() {
  return (
    <section className="demo" aria-label="Notebook demonstration">
      <div className="demo-heading">
        <div>
          <p className="kicker">FinThesis Research</p>
          <h2>Start an investigation</h2>
        </div>
        <Link href="/research/getting-started">Python guide →</Link>
      </div>
      <Demonstration
        views={research.map(([label, language, source, title, text, path]) => ({
          label,
          content: (
            <>
              <Example language={language} source={source} />
              <div>
                <h3>{title}</h3>
                <p>{text}</p>
                <Link href={path}>Read the guide →</Link>
              </div>
            </>
          ),
        }))}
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
            <Link href="/research/templates">Notebook templates</Link>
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
      <ResearchExample />
      <footer>
        <Link href="/introduction">Browse documentation →</Link>
        <Link href="/reference/acquisition-sources">Supported data</Link>
        <a href={repository + "/blob/main/ROADMAP.md"}>Roadmap</a>
        <a href={repository + "/blob/main/CONTRIBUTING.md"}>Contribute</a>
      </footer>
    </main>
  );
}
