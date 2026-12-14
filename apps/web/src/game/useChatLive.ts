import { useEffect } from 'react';
import { useQueryClient } from '@tanstack/react-query';

export function useChatLive(email: string, world: string, channel: string, enabled: boolean) {
  const client = useQueryClient();
  useEffect(() => {
    if (!enabled) return;
    let socket: WebSocket | undefined;
    let retry: ReturnType<typeof setTimeout>;
    let watchdog: ReturnType<typeof setTimeout>;
    let delay = 1000;
    let stopped = false;
    const refresh = () => void client.invalidateQueries({
      queryKey: ['game', email, 'chat', world, channel],
    });
    const connect = () => {
      const url = new URL(`/api/v1/worlds/${world}/chat/live`, location.href);
      url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
      url.searchParams.set('channel', channel);
      const connection = new WebSocket(url);
      socket = connection;
      const expectFrame = () => {
        clearTimeout(watchdog);
        watchdog = setTimeout(() => connection.close(), 45000);
      };
      expectFrame();
      connection.onmessage = event => {
        if (stopped || typeof event.data !== 'string') return;
        let frame: { type?: string } | null;
        try {
          frame = JSON.parse(event.data);
        } catch {
          return;
        }
        if (frame?.type === 'sync' || frame?.type === 'heartbeat') expectFrame();
        if (frame?.type === 'sync') {
          delay = 1000;
          refresh();
        }
      };
      connection.onclose = event => {
        clearTimeout(watchdog);
        if (stopped) return;
        refresh();
        if (event.code === 4401 || event.code === 4403) return;
        retry = setTimeout(connect, delay);
        delay = Math.min(delay * 2, 30000);
      };
    };
    connect();
    return () => {
      stopped = true;
      clearTimeout(retry);
      clearTimeout(watchdog);
      socket?.close();
    };
  }, [client, email, world, channel, enabled]);
}
