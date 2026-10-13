import { resolve } from 'node:path';

import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import { defineConfig, loadEnv } from 'vite';

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');
  const apiTarget = env.VITE_API_URL || 'http://localhost:8000';
  return {
    server: {
      port: Number(env.VITE_PORT || 5180),
      strictPort: true,
      // The API and the recording audio are same-origin from the browser's point of view.
      proxy: { '/api': { target: apiTarget, changeOrigin: true } },
    },
    resolve: { alias: { '@': resolve(import.meta.dirname, 'src') } },
    plugins: [react(), tailwindcss()],
  };
});
