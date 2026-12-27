import Link from "next/link";
import { Brand, repository } from "@/lib/layout.shared";
import { sharing } from "@/lib/metadata";
import Ask from "@/components/ask";

export const metadata = sharing(
  "FinThesis documentation",
  "Set up FinThesis, do one task, understand how it works, look up a detail or fix a problem.",
);

const sections: [string, string, [string, string][]][] = [
  [
    "Start",
    "New here? Set up and open your first project.",
    [
      ["Set up Studio", "getting-started/installation"],
      ["Your first project", "start/first-project"],
      ["Find your way around", "start/find-your-way"],
    ],
  ],
  [
    "Guides",
    "Do one thing, step by step.",
    [
      ["Add your own data", "workflows/acquisition/add-data"],
      ["Create a notebook", "research/notebooks"],
      ["Start from a template", "research/templates"],
      ["Share an environment", "research/environments"],
      ["Track a study", "research/studies"],
      ["Start from a paper", "research/papers"],
      ["Follow market news", "workflows/news"],
      ["Connect GitHub", "workflows/github-login"],
    ],
  ],
  [
    "Concepts",
    "Understand how it works.",
    [
      ["How it fits together", "concepts/how-it-fits"],
      ["Projects", "concepts/projects"],
      ["Datasets", "concepts/datasets"],
      ["Data model", "concepts/data-model"],
      ["Imbalance", "concepts/imbalance"],
      ["When did you know?", "concepts/first-seen"],
    ],
  ],
  [
    "Reference",
    "Look up an exact detail.",
    [
      ["MarketData", "research/python-api"],
      ["File formats", "reference/data-formats/publications"],
      ["Settings", "reference/configuration"],
      ["Commands", "reference/cli"],
      ["Shortcuts", "reference/shortcuts"],
    ],
  ],
  [
    "Fix a problem",
    "Something broke. Start with what you see.",
    [
      ["A file will not import", "fix/file-will-not-import"],
      ["Gaps in a recording", "fix/gaps-in-a-recording"],
      ["A notebook will not open", "fix/notebook-will-not-open"],
      ["A news source stopped working", "fix/news-source-stopped"],
    ],
  ],
];

export default function Home() {
  return (
    <main className="need">
      <nav aria-label="Main">
        <Link href="/">
          <Brand />
        </Link>
        <Link href="/overview">What FinThesis does</Link>
        <Link href="/introduction">All documentation</Link>
        <a href={repository}>GitHub ↗</a>
      </nav>
      <h1>What do you need?</h1>
      <Ask />
      <div className="need-sections">
        {sections.map(([name, text, links]) => (
          <section key={name}>
            <h2>{name}</h2>
            <p>{text}</p>
            <ul>
              {links.map(([label, path]) => (
                <li key={path}>
                  <Link href={"/" + path}>{label}</Link>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    </main>
  );
}
