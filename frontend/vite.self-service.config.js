import { defineConfig } from 'vite'
import { fileURLToPath } from 'node:url'

export default defineConfig({
  build: {
    outDir: 'dist-self-service',
    rollupOptions: { input: fileURLToPath(new URL('./self-service.html', import.meta.url)) },
  },
})
