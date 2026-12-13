/**
 * Sends a message to the content script and injects it only when nothing answers.
 * An unanswered message means the script is missing, or is left over from before an
 * extension reload and no longer listens. Injecting every time is not needed.
 */
export async function sendOrInject<R>(
  send: () => Promise<R | undefined>,
  inject: () => Promise<void>,
): Promise<R> {
  try {
    const answer = await send();
    if (answer !== undefined) return answer;
  } catch {
    // No receiver in the tab: fall through and inject.
  }
  await inject();
  const answer = await send();
  if (answer === undefined) throw new Error('The content script did not answer.');
  return answer;
}