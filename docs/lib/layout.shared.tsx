import type { BaseLayoutProps } from "fumadocs-ui/layouts/shared";
export const repository = "https://github.com/flowdrivenml/finthesis";
export function Brand() {
  return (
    <span className="brand">
      <img
        className="on-dark"
        alt="FinThesis"
        src="/finthesis/assets/branding/finthesis-on-dark.svg"
      />
      <img
        className="on-light"
        alt="FinThesis"
        src="/finthesis/assets/branding/finthesis-on-light.svg"
      />
    </span>
  );
}
export const options: BaseLayoutProps = {
  nav: { title: <Brand /> },
  githubUrl: repository,
};
