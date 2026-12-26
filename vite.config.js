import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// base './' keeps the build working under any path.
// In development, /api goes to the local FastAPI (uvicorn on :8000).
export default defineConfig({
  base: './',
  plugins: [react()],
  build: { chunkSizeWarningLimit: 1500 },
  server: { proxy: { '/api': 'http://localhost:8000', '/opds': 'http://localhost:8000' } },
});
