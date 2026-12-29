import Link from "next/link";
import { Brand, repository } from "@/lib/layout.shared";
import { sharing } from "@/lib/metadata";
import { Mark } from "@/components/diagrams/mark";
import Tools from "@/components/tools";
import { Demonstration } from "@/components/demonstration";
import { Example } from "@/components/example";

export const metadata = sharing(
  "FinThesis · Every thesis begins with data.",
  "Get market data, add your own files and investigate them in notebooks on your own computer.",
);

const stages = [
  [
    "acquisition",
    "Get data",
    "Download history from exchange archives and public sources.",
    "workflows/data#get-data",
  ],
  [
    "normalization",
    "My data",
    "Add your own files, look inside them and check them.",
    "workflows/data#my-data",
  ],
  [
    "merge",
    "Instruments",
    "One list of everything that can be traded, with its details.",
    "workflows/data#instruments",
  ],
  [
    "research",
    "Investigate",
    "Keep notebooks in projects and read your data in Python.",
    "research",
  ],
] as const;

const research = [
  [
    "Project",
    "bash",
    "ft research init liquidity\nft research notebook liquidity analysis --editor marimo\nft research open liquidity --notebook analysis.py",
    "Keep each investigation together",
    "Start a local project with a notebook. Studio also lets you choose a template and an isolated Python environment.",
    "/workflows/studio",
  ],
  [
    "Add",
    "bash",
    "ft data add recording.csv --name mine/btc/trades --type trades --source mine\nft data list",
    "Add a file of your own",
    "The file stays where it is unless you ask for a copy.",
    "/workflows/data",
  ],
  [
    "Read",
    "python",
    'from forge.datastore import data\n\ntrades = data("mine/btc/trades", start="2026-01-01", end="2026-02-01")',
    "Read a dataset",
    "A notebook reads a dataset by the name shown in My data.",
    "/workflows/data#projects",
  ],
] as const;

function ResearchExample() {
  return (
    <section className="demo" aria-label="Notebook demonstration">
      <div className="demo-heading">
        <div>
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
          <h1>
            Every thesis <br />
            begins with <em>data.</em>
          </h1>
          <p>
            Get historical market data or add your own files, and investigate
            them in notebooks on your own computer.
          </p>
          <div className="actions" id="get-your-first-dataset">
            <Link href="/getting-started/quickstart">
              Quick start <span>→</span>
            </Link>
          </div>
          <div className="more">
            <Link href="/research/templates">Notebook templates</Link>
            <Link href="/workflows/studio">FinThesis Studio</Link>
            <Link href="/workflows/data">Bring your own data</Link>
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
            </li>
          ))}
        </ul>
      </section>
      <ResearchExample />
      <footer>
        <Link href="/introduction">Browse documentation →</Link>
        <Link href="/workflows/data">Your data</Link>
        <a href={repository + "/blob/main/ROADMAP.md"}>Roadmap</a>
        <a href={repository + "/blob/main/CONTRIBUTING.md"}>Contribute</a>
      </footer>
    </main>
  );
}
