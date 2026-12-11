import tailwindcss from '@tailwindcss/vite';
import { defineConfig } from 'wxt';

const apiUrl = new URL(import.meta.env.WXT_API_URL ?? 'http://localhost:8000');
const localApi = ['localhost', '127.0.0.1', '[::1]'].includes(apiUrl.hostname);

// See https://wxt.dev/api/reference/wxt/interfaces/inlineconfig.html
export default defineConfig({
  modules: ['@wxt-dev/module-react'],
  manifest: {
    name: 'ConstantaE',
    default_locale: 'ro',
    description: '__MSG_extensionDescription__',
    // activeTab + scripting: the popup injects the content script into the current tab.
    permissions: ['activeTab', 'scripting', 'storage'],
    // Lets the background worker call the backend.
    host_permissions: [`${apiUrl.protocol}//${apiUrl.hostname}/*`],
  },
  hooks: {
    // The content script matches localhost so the tests can reach qa/pages, and WXT turns
    // that into a *://localhost/* host permission. A build for a hosted backend (#111
    // releases) must not read pages served from the user's own computer, so drop it there.
    'build:manifestGenerated': (_wxt, manifest) => {
      if (localApi) return;
      const notLocal = (permission: string) => !/^[*a-z]+:\/\/localhost\//.test(permission);
      manifest.host_permissions = manifest.host_permissions?.filter(notLocal);
      // Firefox's MV2 build keeps host permissions in `permissions`.
      manifest.permissions = manifest.permissions?.filter((permission) => notLocal(String(permission)));
    },
  },
  vite: () => ({
    plugins: [tailwindcss()],
    // Lets the extension import the shared mock data from ../shared.
    server: { fs: { allow: ['..'] } },
  }),
});
