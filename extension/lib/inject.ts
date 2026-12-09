import { browser } from 'wxt/browser';
import { type Message, unwrap } from './messages';
import { sendOrInject } from './send-or-inject';

const CONTENT_SCRIPT_FILE = '/content-scripts/content.js';

/**
 * Injects the content script into a tab. Needs the `activeTab` permission, which the
 * browser grants when the user opens the popup. Safe to call again: the script replaces
 * its own listener instead of adding a second one.
 */
export async function injectContentScript(tabId: number): Promise<void> {
  await browser.scripting.executeScript({
    target: { tabId },
    files: [CONTENT_SCRIPT_FILE as never],
  });
}

/** Messages the tab's content script, injecting it first only if it does not answer. */
export async function sendToTabInjecting<T>(tabId: number, message: Message): Promise<T> {
  const reply = await sendOrInject(
    () => browser.tabs.sendMessage(tabId, message),
    () => injectContentScript(tabId),
  );
  return unwrap<T>(reply);
}