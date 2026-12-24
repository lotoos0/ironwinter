import { defineConfig } from 'vite';
// @ts-expect-error plain Node guard plugin
import { artGuardPlugin } from './plugins/artGuard.mjs';
export default defineConfig(({ mode }) => ({
  plugins: [artGuardPlugin()],
  server: { proxy: { '/api': { target: 'http://127.0.0.1:8000', ws: true } } },
  build: mode === 'showcase' ? {
    outDir: '../../output/ui-01-dist',
    assetsInlineLimit: 0,
    rollupOptions: { input: 'showcase.html', output: { assetFileNames: 'assets/[name][extname]' } },
  } : mode === 'city-trial' ? {
    outDir: '../../output/ui-03a-dist', assetsInlineLimit: 0,
  } : { assetsInlineLimit: 0 },
}));
