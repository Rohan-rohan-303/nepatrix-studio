import { vi } from 'vitest';

export interface MockCall {
  url: string;
  init?: RequestInit;
}

export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' }
  });
}

export function mockFetch(
  handler: (url: string, init?: RequestInit) => Response | Promise<Response>
): { calls: MockCall[] } {
  const calls: MockCall[] = [];
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url =
      typeof input === 'string'
        ? input
        : input instanceof URL
          ? input.toString()
          : input.url;
    calls.push({ url, init });
    return handler(url, init);
  });
  vi.stubGlobal('fetch', fn);
  return { calls };
}

export function bodyOf(call: MockCall | undefined): Record<string, unknown> {
  if (!call?.init?.body) return {};
  return JSON.parse(String(call.init.body)) as Record<string, unknown>;
}
