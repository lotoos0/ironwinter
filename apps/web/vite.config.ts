import { defineConfig } from 'vite';
export default defineConfig(({ mode }) => ({
  server: { proxy: { '/api': { target: 'http://127.0.0.1:8000', ws: true } } },
  build: mode === 'showcase' ? {
    outDir: '../../output/ui-01-dist',
    assetsInlineLimit: 0,
    rollupOptions: { input: 'showcase.html', output: { assetFileNames: 'assets/[name][extname]' } },
  } : mode === 'city-trial' ? {
    outDir: '../../output/ui-03a-dist', assetsInlineLimit: 0,
  } : { assetsInlineLimit: 0 },
}));
