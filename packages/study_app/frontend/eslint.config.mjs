import globals from "globals";
import reactHooks from "eslint-plugin-react-hooks";
import tseslint from "typescript-eslint";

const sharedGlobals = {
  ...globals.browser,
  ...globals.node,
};
const testGlobals = {
  ...sharedGlobals,
  afterAll: "readonly",
  afterEach: "readonly",
  beforeAll: "readonly",
  beforeEach: "readonly",
  describe: "readonly",
  expect: "readonly",
  it: "readonly",
  test: "readonly",
  vi: "readonly",
};

export default [
  {
    ignores: ["dist/**", "node_modules/**", "src/api/generated/openapi.ts"],
    linterOptions: {
      reportUnusedDisableDirectives: "error",
    },
  },
  {
    files: [
      "src/**/*.{ts,tsx}",
      "e2e/**/*.ts",
      "vite.config.ts",
      "playwright.config.ts",
    ],
    languageOptions: {
      parser: tseslint.parser,
      parserOptions: {
        ecmaFeatures: {
          jsx: true,
        },
        ecmaVersion: "latest",
        sourceType: "module",
      },
      globals: sharedGlobals,
    },
    plugins: {
      "react-hooks": reactHooks,
    },
    rules: {
      "react-hooks/rules-of-hooks": "error",
    },
  },
  {
    files: [
      "src/**/*.{ts,tsx}",
      "vite.config.ts",
      "playwright.config.ts",
    ],
    ignores: [
      "src/**/*.test.ts",
      "src/**/*.test.tsx",
      "src/browserStorage.ts",
      "src/api/generated/openapi.ts",
    ],
    rules: {
      "no-restricted-syntax": [
        "error",
        {
          selector: "MemberExpression[object.name='window'][property.name='localStorage']",
          message: "Use localBrowserStorage from src/browserStorage.ts.",
        },
        {
          selector: "MemberExpression[object.name='window'][property.name='sessionStorage']",
          message: "Use sessionBrowserStorage from src/browserStorage.ts.",
        },
        {
          selector: "MemberExpression[object.name='localStorage']",
          message: "Use localBrowserStorage from src/browserStorage.ts.",
        },
        {
          selector: "MemberExpression[object.name='sessionStorage']",
          message: "Use sessionBrowserStorage from src/browserStorage.ts.",
        },
      ],
    },
  },
  {
    files: ["src/**/*.test.{ts,tsx}", "e2e/**/*.ts"],
    languageOptions: {
      globals: testGlobals,
    },
    rules: {
      "no-restricted-syntax": [
        "error",
        {
          selector: "NewExpression[callee.name='QueryClient']",
          message:
            "Use createTestQueryClient from src/test/queryClient.ts so test QueryClients are tracked and cleaned up automatically.",
        },
      ],
    },
  },
];
