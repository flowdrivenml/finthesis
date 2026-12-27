/** The target environment last chosen in Discover, per data environment. */
export const environmentKey = (scope: string) => "discover:env:" + scope;

export const savedEnvironment = (scope: string) =>
  localStorage.getItem(environmentKey(scope)) ?? "standard";
