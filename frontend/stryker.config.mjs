/** @type {import('@stryker-mutator/api/core').PartialStrykerOptions} */
export default {
  // Explicit: with pnpm's isolated node_modules, Stryker's default glob "@stryker-mutator/*" only looks next to its
  // own install folder in the virtual store and finds no test runner.
  plugins: ['@stryker-mutator/vitest-runner'],
  testRunner: 'vitest',
  vitest: { configFile: 'vitest.config.ts' },
  mutate: ['src/**/*.{ts,tsx}', '!src/main.tsx'],
  // test/private stays out of Stryker's sandbox (hidden tests exist only on the user's machine)
  ignorePatterns: ['test/private', 'test/e2e', 'dist', 'reports'],
  coverageAnalysis: 'perTest',
  reporters: ['clear-text', 'progress', 'json'],
  jsonReporter: { fileName: 'reports/mutation/mutation.json' },
  cleanTempDir: 'always',
};
