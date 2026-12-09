import { analyzePage, getAnalysis, getMe, initializeAuthStorage, logIn, logOut, signUp } from '@/lib/api';
import { AuthError, type Message, reply } from '@/lib/messages';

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
        void reply(async () => {
          if (sender.id !== browser.runtime.id
            || sender.url?.split(/[?#]/)[0] !== browser.runtime.getURL('/popup.html')) {
            throw new AuthError('authRequestNotAllowed');
          }
          return accountAction(async () => {
            switch (message.type) {
              case 'SIGN_UP': return signUp(message.credentials);
              case 'LOG_IN': return logIn(message.credentials);
              case 'LOG_OUT': return logOut();
              case 'GET_ME': return getMe();
            }
          });
        }, sendResponse);
        return true;
      default:
        return false;
    }
  });
});
