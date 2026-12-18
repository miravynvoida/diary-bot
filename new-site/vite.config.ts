import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import path from 'path';
import {defineConfig} from 'vite';
import {VitePWA} from 'vite-plugin-pwa';

export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
    VitePWA({
      registerType: 'autoUpdate',
      includeAssets: ['pwa-icon.svg'],
      manifest: {
        name: 'Электронный журнал ВВФ МТУСИ',
        short_name: 'Журнал ВВФ',
        description: 'Дневник и журнал групп ВВФ МТУСИ',
        theme_color: '#0f1419',
        background_color: '#0f1419',
        display: 'standalone',
        lang: 'ru',
        start_url: '/',
        scope: '/',
        id: '/',
        orientation: 'any',
        icons: [
          {
            src: 'pwa-icon.svg',
            sizes: 'any',
            type: 'image/svg+xml',
            purpose: 'any maskable',
          },
        ],
      },
      workbox: {
        // Shell: HTML + assets. API не кэшируем в SW (токены / admin) — только IndexedDB на клиенте.
        navigateFallback: '/index.html',
        runtimeCaching: [
          {
            urlPattern: ({request, url}) =>
              request.destination === 'style' ||
              request.destination === 'script' ||
              request.destination === 'worker' ||
              url.pathname.startsWith('/assets/'),
            handler: 'CacheFirst',
            options: {
              cacheName: 'journal-shell-assets',
              expiration: {maxEntries: 80, maxAgeSeconds: 60 * 60 * 24 * 30},
            },
          },
        ],
      },
      devOptions: {enabled: false},
    }),
  ],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, '.'),
    },
  },
  server: {
    // В dev-режиме API берём у локально запущенного бэкенда (python3 run.py, PORT=3000)
    proxy: {
      '/api': process.env.VITE_API_PROXY || 'http://localhost:3000',
      '/static': process.env.VITE_API_PROXY || 'http://localhost:3000',
    },
  },
});
