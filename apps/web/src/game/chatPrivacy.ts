/** A pending command survives a reload, but a chat draft must not survive sign-out. */
export function forgetPendingChat(storage: Storage) {
  for (let i = storage.length - 1; i >= 0; i--) {
    const key = storage.key(i);
    if (!key?.startsWith('ironwinter-pending:')) continue;
    try {
      const command = JSON.parse(storage.getItem(key) || 'null');
      if (typeof command?.path === 'string' && /^\/worlds\/[^/]+\/chat(?:\/|$)/.test(command.path))
        storage.removeItem(key);
    } catch { /* Leave unrelated or malformed records alone. */ }
  }
}
