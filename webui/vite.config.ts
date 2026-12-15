import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// base './' — build output is mounted as static files by the FastAPI backend.
export default defineConfig({
  base: './',
  plugins: [react()],
  build: {
    outDir: 'dist',
  },
  server: {
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8765',
        changeOrigin: true,
      },
    },
  },
});
