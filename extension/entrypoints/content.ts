import { drawBadges } from '@/lib/badges';
import { extractPage } from '@/lib/extract';
import { type Message, reply } from '@/lib/messages';

// Injected by the popup into the current tab (lib/inject.ts), so it works on every shop
// without a host permission for all sites (owner: E~tefana).
export default defineContentScript({
  registration: 'runtime',
  // Only the saved test pages in qa/pages. Other sites rely on `activeTab`.
  matches: ['*://localhost/*'],
  main() {
    // The popup injects on every open; a second copy would answer twice.
    const flags = globalThis as { __constantaeInjected?: boolean };
    if (flags.__constantaeInjected) return;
    flags.__constantaeInjected = true;

    browser.runtime.onMessage.addListener((message: Message, _sender, sendResponse) => {
      switch (message.type) {
        case 'EXTRACT_PAGE':
          void reply(() => extractPage(document, location.href), sendResponse);
          return true;
        case 'SHOW_BADGES':
          void reply(() => drawBadges(message.images), sendResponse);
          return true;
        default:
          return false;
      }
    });
  },
});
