import { defineConfig } from 'vite'
import tailwindcss from '@tailwindcss/vite'

const backend = process.env.BID_API_PROXY || 'http://127.0.0.1:3000'

export default defineConfig({
  plugins: [tailwindcss()],
  server: { proxy: { '/api': backend, '/demo-config': backend, '/demo-session': backend } },
})
