import { afterEach, describe, expect, it, vi } from 'vitest';
import { isRedirect } from '@sveltejs/kit';
import { load as rootLoad } from './+page';
import { load as boardLoad } from './board/+page';
import { load as storyLoad } from './stories/[slug]/+page';
import type { Story } from '$lib/types';
import { jsonResponse, mockFetch } from '../test/helpers';

afterEach(() => {
  vi.unstubAllGlobals();
});

const story: Story = {
  slug: 'momo-ad',
  title: 'Momo ad',
  series: 'labs',
  status: 'IDEA',
  priority: 0,
  platforms: ['tiktok'],
  owner: 'rohan',
  gates: {},
  created_at: '2026-12-25T00:00:00Z',
  updated_at: '2026-12-25T00:00:00Z'
};

describe('route loads', () => {
  it('redirects the root route to the board', () => {
    try {
      rootLoad({} as never);
      expect.unreachable('root load should redirect');
    } catch (error) {
      expect(isRedirect(error)).toBe(true);
      if (isRedirect(error)) expect(error.location).toBe('/board');
    }
  });

  it('loads board stories through the API client', async () => {
    const { calls } = mockFetch(() => jsonResponse([story]));
    const data = (await boardLoad({} as never)) as { stories: Story[] };
    expect(data.stories).toEqual([story]);
    expect(calls[0].url).toBe('/api/stories');
  });

  it('loads the story workspace and filters storage to that story', async () => {
    const entries = [
      {
        sha256: 'a'.repeat(64),
        path: 'stories/momo-ad/clip.mp4',
        state: 'local',
        size: 10,
        local_exists: true,
        local_hash_matches: true,
        changed: false,
        missing_local: false,
        pinned: false,
        locked_by: null
      },
      {
        sha256: 'b'.repeat(64),
        path: 'stories/other/clip.mp4',
        state: 'cold',
        size: 20,
        local_exists: false,
        local_hash_matches: null,
        changed: false,
        missing_local: false,
        pinned: false,
        locked_by: null
      }
    ];
    const { calls } = mockFetch((url) => {
      if (url === '/api/stories/momo-ad') return jsonResponse(story);
      if (url === '/api/stories/momo-ad/scripts') {
        return jsonResponse([
          {
            version: 'v1',
            script: {
              platform: 'tiktok',
              language: 'ne',
              hook: '',
              beats: [],
              text: 'First draft',
              word_count: 2,
              est_duration: 0.8,
              based_on: null
            }
          }
        ]);
      }
      if (url === '/api/stories/momo-ad/sources') {
        return jsonResponse({
          sources: [
            {
              url: 'https://example.com',
              publisher: 'Example',
              published_at: null,
              type: 'primary',
              verified: true,
              notes: null
            }
          ],
          facts: '- Fact'
        });
      }
      if (url === '/api/storage/status') return jsonResponse({ entries, summary: {} });
      throw new Error(`Unexpected URL: ${url}`);
    });

    const data = (await storyLoad({ params: { slug: 'momo-ad' } } as never)) as {
      slug: string;
      story: Story;
      scripts: unknown[];
      sources: unknown[];
      facts: string;
      storageEntries: unknown[];
    };

    expect(data.slug).toBe('momo-ad');
    expect(data.story).toEqual(story);
    expect(data.scripts).toHaveLength(1);
    expect(data.sources).toHaveLength(1);
    expect(data.facts).toBe('- Fact');
    expect(data.storageEntries).toEqual([entries[0]]);
    expect(calls.map((call) => call.url).sort()).toEqual(
      [
        '/api/stories/momo-ad',
        '/api/stories/momo-ad/scripts',
        '/api/stories/momo-ad/sources',
        '/api/storage/status'
      ].sort()
    );
  });

  it('propagates API errors from story loads', async () => {
    mockFetch(() => jsonResponse({ detail: 'Story not found: nope' }, 404));
    await expect(
      storyLoad({ params: { slug: 'nope' } } as never)
    ).rejects.toThrow('Story not found: nope');
  });
});
