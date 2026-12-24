import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  ApiError,
  createScript,
  createStory,
  detailToMessage,
  getScriptDiff,
  getStories,
  getStorageStatus,
  getStory,
  moveStory,
  saveFacts,
  saveSources,
  storageAction,
  updateStory
} from './api';
import { bodyOf, jsonResponse, mockFetch } from '../test/helpers';
import type { Story } from './types';

afterEach(() => {
  vi.unstubAllGlobals();
});

const story: Story = {
  slug: 'momo',
  title: 'Momo',
  series: 'labs',
  status: 'IDEA',
  priority: 0,
  platforms: ['tiktok'],
  owner: 'rohan',
  gates: {},
  created_at: '2026-12-25T00:00:00Z',
  updated_at: '2026-12-25T00:00:00Z'
};

describe('detailToMessage', () => {
  it('extracts strings, validation arrays, gate reasons, and storage failures', () => {
    expect(detailToMessage('Not found', 404)).toBe('Not found');
    expect(detailToMessage([{ loc: ['body', 'title'], msg: 'Field required' }], 422)).toBe(
      'title: Field required'
    );
    expect(detailToMessage({ reasons: ['facts_verified must be true', 'second'] }, 409)).toBe(
      'facts_verified must be true; second'
    );
    expect(detailToMessage({ message: 'Failed', result: { failed: { abcdef123456: 'corrupt' } } }, 502)).toBe(
      'Failed (abcdef12: corrupt)'
    );
    expect(detailToMessage({ message: 'Storage failed' }, 502)).toBe('Storage failed');
    expect(detailToMessage({ errors: ['bad url'] }, 422)).toBe('Validation failed: bad url');
    expect(detailToMessage(null, 500)).toBe('Request failed (500)');
  });
});

describe('API client', () => {
  it('loads stories and story details', async () => {
    const { calls } = mockFetch(() => jsonResponse([story]));
    await expect(getStories()).resolves.toEqual([story]);
    expect(calls[0].url).toBe('/api/stories');

    mockFetch(() => jsonResponse(story));
    await expect(getStory('momo')).resolves.toEqual(story);
  });

  it('creates and patches stories with JSON bodies', async () => {
    const { calls } = mockFetch(() => jsonResponse(story, 201));
    await createStory({ slug: 'momo', title: 'Momo', platforms: ['tiktok'] });
    expect(calls[0].init?.method).toBe('POST');
    expect(calls[0].init?.headers).toBeInstanceOf(Headers);
    expect((calls[0].init?.headers as Headers).get('Content-Type')).toBe('application/json');
    expect(bodyOf(calls[0])).toEqual({ slug: 'momo', title: 'Momo', platforms: ['tiktok'] });

    const patched = mockFetch(() => jsonResponse(story));
    await updateStory('momo', { title: 'New title', gates: { facts_verified: true } });
    expect(patched.calls[0].init?.method).toBe('PATCH');
    expect(patched.calls[0].url).toBe('/api/stories/momo');
    expect(bodyOf(patched.calls[0])).toEqual({
      title: 'New title',
      gates: { facts_verified: true }
    });
  });

  it('sends move status and optional kill reason', async () => {
    const { calls } = mockFetch(() => jsonResponse(story));
    await moveStory('momo', 'SCRIPTING');
    await moveStory('momo', 'KILLED', 'duplicate');
    expect(bodyOf(calls[0])).toEqual({ status: 'SCRIPTING' });
    expect(bodyOf(calls[1])).toEqual({ status: 'KILLED', reason: 'duplicate' });
  });

  it('creates scripts and builds diff URLs safely', async () => {
    const { calls } = mockFetch((url) => {
      if (url.includes('/diff?')) {
        return jsonResponse({ a: 'v1', b: 'v2', unified: '', lines: [] });
      }
      return jsonResponse({ version: 'v1', script: {} }, 201);
    });
    await createScript('momo', { platform: 'tiktok', text: 'hello world' });
    expect(calls[0].url).toBe('/api/stories/momo/scripts');
    expect(bodyOf(calls[0])).toEqual({ platform: 'tiktok', text: 'hello world' });

    await getScriptDiff('momo', 'v1', 'v2');
    expect(calls[1].url).toBe('/api/stories/momo/diff?a=v1&b=v2');
  });

  it('saves sources and facts', async () => {
    const source = {
      url: 'https://example.com',
      publisher: 'Example',
      published_at: null,
      type: 'primary' as const,
      verified: false,
      notes: null
    };
    const { calls } = mockFetch((url) => {
      if (url.endsWith('/facts')) return jsonResponse({ facts: 'facts' });
      return jsonResponse({ sources: [source], facts: '' });
    });
    await saveSources('momo', [source]);
    await saveFacts('momo', 'facts');
    expect(calls[0].url).toBe('/api/stories/momo/sources');
    expect(calls[0].init?.method).toBe('PUT');
    expect(bodyOf(calls[0])).toEqual({ sources: [source] });
    expect(calls[1].url).toBe('/api/stories/momo/facts');
    expect(bodyOf(calls[1])).toEqual({ facts: 'facts' });
  });

  it('reads storage status and posts scoped storage actions', async () => {
    const status = mockFetch(() => jsonResponse({ entries: [], summary: {} }));
    await getStorageStatus();
    expect(status.calls[0].url).toBe('/api/storage/status');

    const action = mockFetch(() => jsonResponse({ ok: true }));
    await storageAction('offload', { story: 'momo' });
    expect(action.calls[0].url).toBe('/api/storage/offload');
    expect(bodyOf(action.calls[0])).toEqual({ story: 'momo' });
  });

  it('throws ApiError with parsed details and network failures', async () => {
    mockFetch(() =>
      jsonResponse(
        { detail: { code: 'gate_blocked', reasons: ['facts_verified must be true'] } },
        409
      )
    );
    const error = await moveStory('momo', 'SCRIPTING').catch((err: unknown) => err);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(409);
    expect((error as ApiError).message).toBe('facts_verified must be true');

    vi.stubGlobal('fetch', vi.fn(async () => Promise.reject(new Error('offline'))));
    const network = await getStories().catch((err: unknown) => err);
    expect(network).toBeInstanceOf(ApiError);
    expect((network as ApiError).status).toBe(0);
    expect((network as ApiError).message).toBe('offline');
  });
});
