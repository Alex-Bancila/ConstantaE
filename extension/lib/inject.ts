import { browser } from 'wxt/browser';

const CONTENT_SCRIPT_FILE = '/content-scripts/content.js';

/**
 * Injects the content script into a tab. Needs the `activeTab` permission, which the
 * browser grants when the user opens the popup. Safe to call again: the script ignores
 * a second injection.
 */
export async function injectContentScript(tabId: number): Promise<void> {
  await browser.scripting.executeScript({
    target: { tabId },
    files: [CONTENT_SCRIPT_FILE as never],
  });
}
