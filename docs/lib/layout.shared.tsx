import type { BaseLayoutProps } from "fumadocs-ui/layouts/shared";
export const repository = "https://github.com/flowdrivenml/finthesis";
export function Brand() {
  return (
    <span className="brand">
      <img
        alt=""
        width="42"
        height="42"
        src="/finthesis/assets/branding/FinThesis-avatar.png"
      />
      FinThesis
    </span>
  );
}
export const options: BaseLayoutProps = {
  nav: { title: <Brand /> },
  githubUrl: repository,
};
