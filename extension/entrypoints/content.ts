import { drawBadges } from '@/lib/badges';
import { extractPage, fetchPolicyText } from '@/lib/extract';
import { type Message, reply } from '@/lib/messages';

type MessageListener = (message: Message, sender: unknown, sendResponse: (response: unknown) => void) => boolean;

// Injected by the popup into the current tab (lib/inject.ts), so it works on every shop
// without a host permission for all sites (owner: Ștefana).
export default defineContentScript({
  registration: 'runtime',
  // Only the saved test pages in qa/pages. Other sites rely on `activeTab`.
  matches: ['*://localhost/*'],
  main() {
    // The popup can inject this script more than once into the same tab, and after an
    // extension reload the previous copy is still there but no longer works. Each copy
    // replaces the listener of the one before, so exactly one working listener remains.
    const state = globalThis as { __constantaeListener?: MessageListener };
    if (state.__constantaeListener) {
      try {
        browser.runtime.onMessage.removeListener(state.__constantaeListener);
      } catch {
        // The old copy belongs to a context that no longer exists.
      }
    }

    const listener: MessageListener = (message, _sender, sendResponse) => {
      switch (message.type) {
        case 'EXTRACT_PAGE':
          void reply(async () => {
            const page = extractPage(document, location.href);
            return { ...page, policyText: await fetchPolicyText(document) };
          }, sendResponse);
          return true;
        case 'SHOW_BADGES':
          void reply(() => drawBadges(message.images), sendResponse);
          return true;
        default:
          return false;
      }
    };
    state.__constantaeListener = listener;
    browser.runtime.onMessage.addListener(listener);
  },
});
