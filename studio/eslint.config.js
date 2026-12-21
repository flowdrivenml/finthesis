import tseslint from "typescript-eslint";
export default [
  { ignores: ["src/schema.d.ts"] },
  ...tseslint.configs.recommended,
];
