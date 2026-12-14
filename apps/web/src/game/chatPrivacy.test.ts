import { expect, test } from 'vitest';
import { forgetPendingChat } from './chatPrivacy';

test('logout removes pending messages and report details without dropping gameplay retries', () => {
  const values = new Map([
    ['ironwinter-pending:one', JSON.stringify({ path: '/worlds/w/chat', body: { body: 'private' } })],
    ['ironwinter-pending:two', JSON.stringify({ path: '/worlds/w/chat/moderation', body: { reason: 'sensitive' } })],
    ['ironwinter-pending:three', JSON.stringify({ path: '/worlds/w/alliances/treasury' })],
    ['ironwinter-pending:bad', '{'],
    ['other', JSON.stringify({ path: '/worlds/w/chat' })],
  ]);
  const storage: Storage = {
    get length() { return values.size; },
    key: i => [...values.keys()][i] ?? null,
    getItem: key => values.get(key) ?? null,
    removeItem: key => values.delete(key),
    setItem: (key, value) => values.set(key, value),
    clear: () => values.clear(),
  };
  forgetPendingChat(storage);
  expect([...values.keys()]).toEqual(['ironwinter-pending:three', 'ironwinter-pending:bad', 'other']);
});
