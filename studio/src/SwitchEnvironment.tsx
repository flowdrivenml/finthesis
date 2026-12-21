import { useMutation, useQueryClient } from "@tanstack/react-query";
import { post, type Context } from "./api";

export function SwitchEnvironment() {
  const context = useQueryClient().getQueryData<Context>(["context"]);
  const target = context?.environment === "testing" ? "production" : "testing";
  const open = useMutation({
    mutationFn: async () => {
      const tab = window.open("about:blank", "_blank");
      if (!tab)
        throw new Error("Allow a new tab to open a separate Studio session.");
      tab.opener = null;
      try {
        const url = await post<string>("/environment?target=" + target);
        tab.location.replace(url);
      } catch (error) {
        tab.close();
        throw error;
      }
    },
  });
  return (
    <section className="panel pad">
      <h2>Registry environment</h2>
      <p className="muted">
        Each environment has its own registry and IDs. Current operations and
        notebooks stay in this session.
      </p>
      <button
        disabled={!context || open.isPending}
        onClick={() => {
          if (
            confirm(
              "Open a separate Studio session for the " + target + " registry?",
            )
          )
            open.mutate();
        }}
      >
        Open {target} in a new tab
      </button>
      {open.error && <p role="alert">{open.error.message}</p>}
    </section>
  );
}
