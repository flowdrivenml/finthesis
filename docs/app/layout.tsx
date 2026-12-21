import { RootProvider } from "fumadocs-ui/provider/next";
import Search from "@/components/search";
import "katex/dist/katex.min.css";
import "@xyflow/react/dist/style.css";
import "./global.css";

export const metadata = {
  title: { default: "FinThesis", template: "%s · FinThesis" },
  icons: { icon: "/finthesis/assets/branding/mark.svg" },
};
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className="flex flex-col min-h-screen">
        <RootProvider
          theme={{ defaultTheme: "dark", enableSystem: false }}
          search={{ SearchDialog: Search }}
        >
          {children}
        </RootProvider>
      </body>
    </html>
  );
}
