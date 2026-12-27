/** Specializations beside the sidebar's Discover link. Links only; nothing is changed. */
import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import { Check, ChevronRight } from "lucide-react";
import { CategoryIcon } from "./icons";
import { grouped, specializationPath } from "./model";
import { useSpecializations } from "./useSpecializations";
import "./Flyout.css";

const NARROW = "(max-width: 840px)";

function useNarrow() {
  const [narrow, set] = useState(() => matchMedia(NARROW).matches);
  useEffect(() => {
    const query = matchMedia(NARROW);
    const change = () => set(query.matches);
    query.addEventListener("change", change);
    return () => query.removeEventListener("change", change);
  }, []);
  return narrow;
}

/** Opens after a pause and closes after a longer one, for a mouse only. */
function useIntent(delay = 150, grace = 300) {
  const [open, setOpen] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  const now = useCallback((next: boolean) => {
    window.clearTimeout(timer.current);
    setOpen(next);
  }, []);
  const later = (next: boolean, wait: number) => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setOpen(next), wait);
  };
  useEffect(() => () => window.clearTimeout(timer.current), []);
  // React counts the portalled panel as part of the row, so one pair is enough.
  const hover = {
    onPointerEnter: (e: React.PointerEvent) => {
      if (e.pointerType === "mouse") later(true, delay);
    },
    onPointerLeave: (e: React.PointerEvent) => {
      if (e.pointerType === "mouse") later(false, grace);
    },
  };
  return { open, now, hover };
}

export default function Flyout({
  children,
  scope,
  navigate,
}: {
  /** The Discover link itself; it still opens Discover. */
  children: React.ReactNode;
  scope: string;
  navigate: (path: string) => void;
}) {
  const narrow = useNarrow();
  const { open, now, hover } = useIntent();
  const id = useId();
  const row = useRef<HTMLDivElement>(null);
  const chevron = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLElement>(null);
  const focusFirst = useRef(false);
  const overview = useSpecializations(scope, open);
  const items = overview.data?.specializations ?? [];
  const followed = items.filter((item) => item.following);

  /** Close and put focus back where the panel was opened from. */
  const leave = () => {
    now(false);
    const button = chevron.current;
    if (button?.offsetParent) button.focus();
    else row.current?.querySelector("a")?.focus();
  };
  const go = (event: React.MouseEvent, path: string) => {
    if (event.metaKey || event.ctrlKey) return;
    event.preventDefault();
    now(false);
    navigate(path);
  };

  // To the right of the row, kept inside the window.
  useLayoutEffect(() => {
    const box = panel.current;
    if (!open || narrow || !box || !row.current) return;
    const at = row.current.getBoundingClientRect();
    const height = box.offsetHeight;
    box.style.left = at.right + 8 + "px";
    box.style.top =
      Math.max(12, Math.min(at.top, window.innerHeight - height - 12)) + "px";
  }, [open, narrow, items.length]);

  useEffect(() => {
    if (!open || !focusFirst.current) return;
    const first = panel.current?.querySelector("a");
    if (!first) return;
    focusFirst.current = false;
    first.focus();
  }, [open, items.length]);

  useEffect(() => {
    if (!open || narrow) return;
    const inside = (target: EventTarget | null) =>
      target instanceof Node &&
      (row.current?.contains(target) || panel.current?.contains(target));
    const press = (e: PointerEvent) => !inside(e.target) && now(false);
    const scroll = (e: Event) =>
      !panel.current?.contains(e.target as Node) && now(false);
    const close = () => now(false);
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (inside(document.activeElement)) leave();
      else now(false);
    };
    document.addEventListener("pointerdown", press);
    document.addEventListener("keydown", key);
    window.addEventListener("scroll", scroll, true);
    window.addEventListener("resize", close);
    window.addEventListener("popstate", close);
    return () => {
      document.removeEventListener("pointerdown", press);
      document.removeEventListener("keydown", key);
      window.removeEventListener("scroll", scroll, true);
      window.removeEventListener("resize", close);
      window.removeEventListener("popstate", close);
    };
  });

  // The panel sits after the page in tab order, so its ends lead back.
  const tab = (e: React.KeyboardEvent) => {
    if (e.key !== "Tab" || narrow) return;
    const links = [...(panel.current?.querySelectorAll("a") ?? [])];
    const end = e.shiftKey ? links[0] : links[links.length - 1];
    if (e.target !== end) return;
    e.preventDefault();
    leave();
  };

  const link = (path: string, label: React.ReactNode, className = "") => (
    <a href={path} className={className} onClick={(e) => go(e, path)}>
      {label}
    </a>
  );
  const content = (
    <nav
      ref={panel}
      id={id}
      aria-label="Specializations"
      className={narrow ? "sb-inline" : "sb-flyout panel"}
      onKeyDown={tab}
    >
      {!overview.data && (
        <p role={overview.error ? "alert" : "status"}>
          {overview.error?.message ?? "Reading…"}
        </p>
      )}
      {!!followed.length && (
        <div className="sb-followed">
          <strong>Following</strong>
          <div>
            {followed.map((item) => (
              <span key={item.id}>
                {link(specializationPath(item.id), item.label, "sb-chip")}
              </span>
            ))}
          </div>
        </div>
      )}
      <div className="sb-groups">
        {grouped(items).map(([group, members]) => (
          <section key={group} aria-label={group}>
            <h3 className={"sb-color-" + members[0].color}>
              <CategoryIcon name={members[0].icon} />
              {group}
            </h3>
            <ul>
              {members.map((item) => (
                <li key={item.id}>
                  {link(
                    specializationPath(item.id),
                    <>
                      {item.label}
                      {item.following && <Check aria-label="Following" />}
                    </>,
                  )}
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
      {!!items.length && (
        <p className="sb-flyout-foot">
          {link("/discover/specializations", `Compare all ${items.length}`)}
          <small>Opening one never contacts GitHub</small>
        </p>
      )}
    </nav>
  );

  return (
    <div
      ref={row}
      className="sb-row"
      {...(narrow ? {} : hover)}
      onKeyDown={(e) => {
        if (e.key !== "ArrowRight" || narrow) return;
        if (!(e.target instanceof HTMLAnchorElement)) return;
        if (panel.current?.contains(e.target)) return;
        e.preventDefault();
        focusFirst.current = true;
        now(true);
      }}
    >
      <div className="sb-split">
        {children}
        <button
          ref={chevron}
          type="button"
          className="sb-chevron"
          aria-label="Show specializations"
          aria-expanded={open}
          aria-controls={open ? id : undefined}
          onClick={(e) => {
            // A click made by the keyboard has no pointer count.
            focusFirst.current = !open && e.detail === 0 && !narrow;
            now(!open);
          }}
        >
          <ChevronRight />
        </button>
      </div>
      {open && (narrow ? content : createPortal(content, document.body))}
    </div>
  );
}
