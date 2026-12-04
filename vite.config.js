import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// base './' so the build works under https://<user>.github.io/x4-flasher/
export default defineConfig({
  base: './',
  plugins: [react()],
  build: { chunkSizeWarningLimit: 1200 },
});
