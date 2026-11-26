import { useRef, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api, ApiError, type CommandResult, type Envelope, type Identity } from '../api/client';

export function useCommand(identity: Identity) {
  const client = useQueryClient();
  const storageKey = `ironwinter-pending:${identity.email}`;
  const [saved, setSaved] = useState<Envelope | null>(() => {
    try {
      const value: unknown = JSON.parse(sessionStorage.getItem(storageKey) || 'null');
      if (value && typeof value === 'object' && 'path' in value && typeof value.path === 'string'
        && /^\/(worlds|admin)\//.test(value.path + '/') && 'key' in value && typeof value.key === 'string'
        && 'body' in value && value.body && typeof value.body === 'object')
        return { path: value.path, key: value.key, body: value.body };
    } catch { /* Invalid stale browser state is not a command. */ }
    return null;
  });
  const inFlight = useRef<Envelope | null>(saved);
  function clear() {
    inFlight.current = null;
    setSaved(null);
    sessionStorage.removeItem(storageKey);
  }
  const mutation = useMutation({
    mutationFn: (envelope: Envelope) => api.command(envelope, identity.csrf),
    onSuccess: async () => {
      clear();
      await client.invalidateQueries({ queryKey: ['game', identity.email] });
    },
    onError: async error => {
      if (!(error instanceof ApiError && error.uncertain)) clear();
      await client.invalidateQueries({ queryKey: ['game', identity.email] });
    },
    retry: false,
  });
  function run(path: string, body: object, onSuccess?: (result: CommandResult) => void) {
    if (inFlight.current || mutation.isPending) return;
    const envelope = { path, body, key: crypto.randomUUID() };
    inFlight.current = envelope;
    setSaved(envelope);
    sessionStorage.setItem(storageKey, JSON.stringify(envelope));
    mutation.mutate(envelope, { onSuccess });
  }
  return { run, busy: mutation.isPending || saved !== null, pending: mutation.isPending,
    uncertain: saved !== null && !mutation.isPending,
    retry: () => { if (inFlight.current && !mutation.isPending) mutation.mutate(inFlight.current); },
    error: mutation.error instanceof ApiError ? mutation.error.code : mutation.error ? 'failed' : '',
    succeeded: mutation.isSuccess,
  };
}

export type GameCommand = ReturnType<typeof useCommand>;
