import { describe, expect, it } from 'vitest';
import {
  BOARD_COLUMNS,
  GATE_BADGES,
  STATUSES,
  columnStories,
  gateActive,
  platformBadge,
  platformsFromInput,
  platformsToInput,
  seriesColor,
  seriesStyle
} from './board';
import type { Story } from './types';

function story(overrides: Partial<Story> = {}): Story {
  return {
    slug: 'momo-ad',
    title: 'Momo ad',
    series: 'labs',
    status: 'IDEA',
    priority: 0,
    platforms: ['youtube'],
    owner: 'rohan',
    gates: {},
    created_at: '2026-12-25T00:00:00Z',
    updated_at: '2026-12-25T00:00:00Z',
    ...overrides
  };
}

describe('board metadata', () => {
  it('covers every workflow status in columns and gate badges', () => {
    expect(BOARD_COLUMNS.map((column) => column.status)).toEqual(STATUSES);
    expect(STATUSES).toContain('KILLED');
    expect(GATE_BADGES.map((badge) => badge.key)).toEqual([
      'facts_verified',
      'script_approved',
      'publish_review'
    ]);
    const gated = BOARD_COLUMNS.filter((column) => column.gated);
    expect(gated.map((column) => [column.status, column.gate])).toEqual([
      ['SCRIPTING', 'facts_verified'],
      ['RECORDING', 'script_approved'],
      ['READY', 'publish_review']
    ]);
  });

  it('formats known and unknown platform badges', () => {
    expect(platformBadge('youtube')).toEqual({ label: 'YouTube', glyph: '▶' });
    expect(platformBadge('TikTok')).toEqual({ label: 'TikTok', glyph: '♪' });
    expect(platformBadge('facebook')).toEqual({ label: 'Facebook', glyph: 'f' });
    expect(platformBadge('threads')).toEqual({ label: 'threads', glyph: 'TH' });
    expect(platformBadge('')).toEqual({ label: '?', glyph: '?' });
  });

  it('assigns deterministic series colours', () => {
    const first = seriesColor('labs');
    expect(first).toMatch(/^#[0-9A-F]{6}$/i);
    expect(seriesColor('labs')).toBe(first);
    expect(seriesColor('LABS')).toBe(first);
    expect(seriesStyle('labs')).toContain(first);
    expect(seriesStyle('labs')).toContain('background:');
    expect(seriesColor('explainers')).toMatch(/^#[0-9A-F]{6}$/i);
  });

  it('checks gates strictly and filters/sorts columns', () => {
    const gated = story({ gates: { facts_verified: true } });
    expect(gateActive(gated, 'facts_verified')).toBe(true);
    expect(gateActive(gated, 'script_approved')).toBe(false);
    expect(gateActive(story({ gates: { facts_verified: 'yes' as unknown as boolean } }), 'facts_verified')).toBe(false);

    const stories = [
      story({ slug: 'b', title: 'Bravo', status: 'IDEA', priority: 1 }),
      story({ slug: 'a', title: 'Alpha', status: 'IDEA', priority: 1 }),
      story({ slug: 'c', title: 'Charlie', status: 'IDEA', priority: 5 }),
      story({ slug: 'd', title: 'Delta', status: 'SCRIPTING', priority: 9 })
    ];
    expect(columnStories(stories, 'IDEA').map((item) => item.slug)).toEqual(['c', 'a', 'b']);
    expect(columnStories(stories, 'SCRIPTING').map((item) => item.slug)).toEqual(['d']);
    expect(columnStories(stories, 'KILLED')).toEqual([]);
  });

  it('parses comma-separated platforms without duplicates', () => {
    expect(platformsFromInput(' youtube, tiktok ,, youtube ')).toEqual(['youtube', 'tiktok']);
    expect(platformsFromInput('')).toEqual([]);
    expect(platformsToInput(['youtube', 'tiktok'])).toBe('youtube, tiktok');
  });
});
