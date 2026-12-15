import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import path from 'node:path';
import { defineConfig, type ProxyOptions } from 'vite';

function createApiProxyConfig(target: string, apiAuthToken?: string): ProxyOptions {
  return {
    target,
    changeOrigin: true,
    xfwd: true,
    ...(apiAuthToken
      ? {
          headers: {
            'X-API-Key': apiAuthToken,
          },
        }
      : {}),
  };
}

export default defineConfig(() => {
  const apiTarget = process.env.FASTAPI_URL || 'http://127.0.0.1:8000';
  const apiAuthToken = process.env.API_AUTH_TOKEN?.trim() || undefined;
  return {
    plugins: [react(), tailwindcss()],
    resolve: {
      alias: {
        '@': path.resolve(import.meta.dirname, '.'),
      },
    },
    server: {
      port: 5173,
      // HMR is disabled in AI Studio via DISABLE_HMR env var.
      // Do not modify—file watching is disabled to prevent flickering during agent edits.
      hmr: process.env.DISABLE_HMR !== 'true',
      // Disable file watching when DISABLE_HMR is true to save CPU during agent edits.
      watch: process.env.DISABLE_HMR === 'true' ? null : {},
      proxy: {
        '/api': createApiProxyConfig(apiTarget, apiAuthToken),
      },
    },
    preview: {
      port: 5173,
      proxy: {
        '/api': createApiProxyConfig(apiTarget, apiAuthToken),
      },
    },
  };
});
