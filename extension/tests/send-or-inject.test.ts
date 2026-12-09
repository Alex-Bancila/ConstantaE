import assert from 'node:assert/strict';
import { describe, test } from 'node:test';
import { sendOrInject } from '../lib/send-or-inject.ts';

describe('sendOrInject (issue 93)', () => {
  test('does not inject when the content script answers', async () => {
    let injected = 0;
    const answer = await sendOrInject(
      async () => ({ ok: true }),
      async () => { injected++; },
    );
    assert.deepEqual(answer, { ok: true });
    assert.equal(injected, 0);
  });

  test('injects once and retries when there is no receiver', async () => {
    let injected = 0;
    const answer = await sendOrInject(
      async () => {
        if (injected === 0) throw new Error('Receiving end does not exist.');
        return 'page';
      },
      async () => { injected++; },
    );
    assert.equal(answer, 'page');
    assert.equal(injected, 1);
  });

  test('injects when a stale listener answers nothing', async () => {
    let injected = 0;
    const answer = await sendOrInject(
      async () => (injected === 0 ? undefined : 'page'),
      async () => { injected++; },
    );
    assert.equal(answer, 'page');
    assert.equal(injected, 1);
  });

  test('fails when it still gets no answer after injecting', async () => {
    let injected = 0;
    await assert.rejects(
      sendOrInject(async () => undefined, async () => { injected++; }),
      /did not answer/,
    );
    assert.equal(injected, 1);
  });
});