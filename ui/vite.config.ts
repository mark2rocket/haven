import { defineConfig } from 'vitest/config'

export default defineConfig({
  publicDir: 'host',
  define: process.env.VITEST ? {} : { 'process.env.NODE_ENV': JSON.stringify('production') },
  build: {
    outDir: '../plugin/dashboard/dist',
    emptyOutDir: true,
    lib: {
      entry: 'src/mount.tsx',
      name: 'Haven',
      formats: ['iife'],
      fileName: () => 'haven.js',
      cssFileName: 'haven'
    }
  },
  test: { environment: 'jsdom', include: ['test/*.test.{ts,tsx}'] }
})
