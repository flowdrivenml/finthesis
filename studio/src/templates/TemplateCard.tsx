import { MoreHorizontal, Plus, Star } from "lucide-react";
import { label } from "../notebooks";
import { category, identity, origins, type Item } from "./model";
import { NotebookCover } from "../covers/NotebookCover";
import { matchTopic } from "../covers/topic";

export function TemplateCard({
  item,
  favorite,
  toggleFavorite,
  open,
  use,
  duplicate,
}: {
  item: Item;
  favorite: boolean;
  toggleFavorite: () => void;
  open: () => void;
  use: () => void;
  duplicate: () => void;
}) {
  const [name, Icon] = category(item);
  const topic = matchTopic(item.name);
  // The editor badge below already names the editor's own package.
  const packages = item.packages.filter(
    (value) => value !== (item.editor === "marimo" ? "marimo" : "jupyterlab"),
  );
  return (
    <article className="tpl-card" data-category={item.category}>
      <div className="between">
        <span className="tpl-icon">
          <Icon />
        </span>
        <button
          type="button"
          className="icon tpl-star"
          aria-pressed={favorite}
          aria-label={`Favorite ${item.title}, ${label[item.editor]}`}
          onClick={toggleFavorite}
        >
          <Star fill={favorite ? "currentColor" : "none"} />
        </button>
      </div>
      <p className="tpl-category">{name}</p>
      <h2>
        <button
          type="button"
          className="tpl-open"
          data-template={identity(item)}
          onClick={open}
        >
          {item.title}
        </button>
      </h2>
      <p className="tpl-description">
        {item.description || "No description yet."}
      </p>
      <ul className="tpl-packages" aria-label="Packages">
        {packages.slice(0, 3).map((value) => (
          <li key={value}>{value}</li>
        ))}
        {packages.length > 3 && <li>+{packages.length - 3}</li>}
      </ul>
      <p className="tpl-facts">
        <span className="tpl-badge">{label[item.editor]}</span>
        <span>{origins[item.scope]}</span>
        <span>
          {item.cells} {item.cells === 1 ? "cell" : "cells"}
        </span>
      </p>
      {topic && <NotebookCover topic={topic} seed={item.name} />}
      <div className="tpl-card-actions">
        <button type="button" onClick={use}>
          <Plus />
          Use template
        </button>
        <details className="tpl-menu">
          <summary aria-label={"More actions for " + item.title}>
            <MoreHorizontal size={18} />
          </summary>
          <div>
            <button type="button" onClick={open}>
              Preview
            </button>
            <button type="button" onClick={duplicate}>
              Duplicate
            </button>
          </div>
        </details>
      </div>
    </article>
  );
}
