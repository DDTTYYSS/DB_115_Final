import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// 第二個前端：npm run dev -- --port 5174
export default defineConfig({
  plugins: [react()],
  server: { port: 5173 },
})
