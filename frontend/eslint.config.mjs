import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  {
    rules: {
      // This app doesn't opt into the React Compiler (`reactCompiler` is off in
      // next.config.ts); this rule is part of that compiler's lint ruleset and
      // flags the ordinary "read a browser-only value (localStorage) or reset
      // error state, then fetch, in a mount effect" pattern used throughout
      // this dashboard's pages — a long-standing, correct React idiom, not a
      // real bug here.
      "react-hooks/set-state-in-effect": "off",
    },
  },
  // Override default ignores of eslint-config-next.
  globalIgnores([
    // Default ignores of eslint-config-next:
    ".next/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
  ]),
]);

export default eslintConfig;
