import { analyzePage, deleteAccount, deleteSavedAnalysis, exportAccount, getAnalysis, getMe, getSavedAnalysis,
  initializeAuthStorage, listSavedAnalyses, logIn, logOut, saveAnalysis, signUp } from '@/lib/api';
import { AuthError, type Message, reply } from '@/lib/messages';
import type { AccountUser } from '@/lib/types';

// All backend calls go through the background worker (owner: Filip). Calls made
// from inside the shop's page would be blocked by the browser's CORS rules.
export default defineBackground(() => {
  void initializeAuthStorage().catch(() => undefined);
  // Account operations run in order, so a late restore cannot overwrite a logout.
  let authQueue = Promise.resolve();
  function accountAction<T>(work: () => Promise<T>): Promise<T> {
    const task = authQueue.then(work);
    authQueue = task.then(() => undefined, () => undefined);
    return task;
  }

  function sessionChanged(user: AccountUser | null, expired = false) {
    // Public account data only; the session token never leaves this worker.
    void browser.runtime.sendMessage({ type: 'SESSION_CHANGED', user, expired }).catch(() => undefined);
  }

  browser.runtime.onMessage.addListener((message: Message, sender, sendResponse) => {
    switch (message.type) {
      case 'ANALYZE':
        void reply(() => analyzePage(message.page), sendResponse);
        return true;
      case 'GET_ANALYSIS':
        void reply(() => getAnalysis(message.analysisId), sendResponse);
        return true;
      case 'SIGN_UP':
      case 'LOG_IN':
      case 'LOG_OUT':
      case 'GET_ME':
      case 'SAVE_ANALYSIS':
      case 'LIST_SAVED_ANALYSES':
      case 'GET_SAVED_ANALYSIS':
      case 'DELETE_SAVED_ANALYSIS':
      case 'EXPORT_ACCOUNT':
      case 'DELETE_ACCOUNT':
        void reply(async () => {
          if (sender.id !== browser.runtime.id
            || !(['/popup.html', '/options.html'] as const).some((path) => sender.url?.split(/[?#]/)[0] === browser.runtime.getURL(path))) {
            throw new AuthError('authRequestNotAllowed');
          }
          return accountAction(async () => {
            try {
              switch (message.type) {
                case 'SIGN_UP': { const user = await signUp(message.credentials); sessionChanged(user); return user; }
                case 'LOG_IN': { const user = await logIn(message.credentials); sessionChanged(user); return user; }
                case 'LOG_OUT': await logOut(); sessionChanged(null); return null;
                case 'GET_ME': return await getMe();
                case 'SAVE_ANALYSIS': return await saveAnalysis(message.analysisId);
                case 'LIST_SAVED_ANALYSES': return await listSavedAnalyses(message.cursor);
                case 'GET_SAVED_ANALYSIS': return await getSavedAnalysis(message.id);
                case 'DELETE_SAVED_ANALYSIS': return await deleteSavedAnalysis(message.id);
                case 'EXPORT_ACCOUNT': return await exportAccount();
                case 'DELETE_ACCOUNT': await deleteAccount(); sessionChanged(null); return null;
              }
            } catch (error) {
              if (error instanceof AuthError && error.code === 'authSessionExpired') sessionChanged(null, true);
              throw error;
            }
          });
        }, sendResponse);
        return true;
      default:
        return false;
    }
  });
});
