import { configDefaults, defineConfig } from 'vitest/config';

// test/private is NOT excluded here on purpose: the hidden-test runner (dispatch.sh, stack.commands.private)
// runs `vitest run test/private` with this config. `pnpm test` excludes test/private in package.json.
export default defineConfig({
  test: {
    environment: 'node',
    include: ['test/**/*.test.ts'],
    exclude: [...configDefaults.exclude, 'test/e2e/**'],
    passWithNoTests: true,
    restoreMocks: true,
    unstubEnvs: true,
    unstubGlobals: true,
  },
});
