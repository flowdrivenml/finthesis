import Link from "next/link";
import { Brand, repository } from "@/lib/layout.shared";
import { pages } from "@/lib/source";
import { sharing } from "@/lib/metadata";
import Tools from "@/components/tools";
import Explorer from "@/components/explorer/explorer";
import "./explorer.css";
import "./integrity.css";

const entry = pages.find((page) => page.slug === "workflows/explorer")!;
export const metadata = sharing(entry.title, entry.description, entry.slug);
export default function WorkflowExplorer() {
  return (
    <main className="we">
      <div className="we-page">
        <header className="we-spread">
          <Link href="/">
            <Brand />
          </Link>
          <nav className="we-row" aria-label="Main">
            <Link href="/workflows">Workflows</Link>
            <Link href="/introduction">
              <span className="we-long">Documentation</span>
              <span className="we-short">Docs</span> ↗
            </Link>
            <a href={repository}>GitHub ↗</a>
            <Tools />
          </nav>
        </header>
        <div className="we-intro">
          <div className="we-label">
            Workflow Explorer　/　Interactive guide
          </div>
          <h1 id="workflow-explorer">
            Follow the data. <em>Inspect the evidence.</em>
          </h1>
          <p>{entry.description}</p>
        </div>
        <Explorer />
      </div>
    </main>
  );
}
