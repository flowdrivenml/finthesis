import { CircleHelp, ShieldAlert, TriangleAlert } from "lucide-react";
import { openReport, SECURITY_ADDRESS } from "./report.ts";
import { useDismiss } from "./useDismiss";
import "./discover/GitHubLogin.css";

export function HelpMenu() {
  const menu = useDismiss();
  return (
    <details ref={menu} className="menu help-menu">
      <summary aria-label="Help">
        <CircleHelp />
        <span>Help</span>
      </summary>
      <div className="menu-panel">
        <button
          type="button"
          onClick={() => {
            menu.current?.removeAttribute("open");
            openReport();
          }}
        >
          <TriangleAlert />
          Report a problem
        </button>
        <a
          className="button"
          href={SECURITY_ADDRESS}
          target="_blank"
          rel="noreferrer"
        >
          <ShieldAlert />
          Report a security problem
        </a>
      </div>
    </details>
  );
}
