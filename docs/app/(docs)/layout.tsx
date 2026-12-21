import { DocsLayout } from "fumadocs-ui/layouts/docs";
import { tree } from "@/lib/source";
import { options } from "@/lib/layout.shared";
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <DocsLayout tree={tree} {...options}>
      {children}
    </DocsLayout>
  );
}
