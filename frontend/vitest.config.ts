import { configDefaults, defineConfig, mergeConfig } from 'vitest/config';
import viteConfig from './vite.config.ts';

// test/private is NOT excluded here on purpose: the hidden-test runner (dispatch.sh, stack.commands.private)
// runs `vitest run test/private` with this config. `pnpm test` excludes test/private in package.json.
export default mergeConfig(
  viteConfig,
  defineConfig({
    test: {
      environment: 'jsdom',
      include: ['test/**/*.test.{ts,tsx}'],
      exclude: [...configDefaults.exclude, 'test/e2e/**'],
      setupFiles: ['./vitest.setup.ts'],
      passWithNoTests: true,
      restoreMocks: true,
      unstubEnvs: true,
      unstubGlobals: true,
    },
  }),
);
