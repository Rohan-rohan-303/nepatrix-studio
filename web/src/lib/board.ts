import type { Story, StoryStatus } from './types';

export const STATUSES: StoryStatus[] = [
  'IDEA',
  'SHORTLISTED',
  'RESEARCHING',
  'SCRIPTING',
  'RECORDING',
  'ASSEMBLY',
  'EDITING',
  'READY',
  'PUBLISHED',
  'ARCHIVED',
  'KILLED'
];

export interface BoardColumnMeta {
  status: StoryStatus;
  label: string;
  gated: boolean;
  gate?: string;
  accent: string;
}

export const BOARD_COLUMNS: BoardColumnMeta[] = [
  { status: 'IDEA', label: 'Idea', gated: false, accent: '#8DA0BD' },
  { status: 'SHORTLISTED', label: 'Shortlisted', gated: false, accent: '#00E5FF' },
  { status: 'RESEARCHING', label: 'Researching', gated: false, accent: '#00E5FF' },
  { status: 'SCRIPTING', label: 'Scripting', gated: true, gate: 'facts_verified', accent: '#875CFF' },
  { status: 'RECORDING', label: 'Recording', gated: true, gate: 'script_approved', accent: '#875CFF' },
  { status: 'ASSEMBLY', label: 'Assembly', gated: false, accent: '#FFB547' },
  { status: 'EDITING', label: 'Editing', gated: false, accent: '#FFB547' },
  { status: 'READY', label: 'Ready', gated: true, gate: 'publish_review', accent: '#FFB547' },
  { status: 'PUBLISHED', label: 'Published', gated: false, accent: '#4ADE80' },
  { status: 'ARCHIVED', label: 'Archived', gated: false, accent: '#8DA0BD' },
  { status: 'KILLED', label: 'Killed', gated: false, accent: '#FF404D' }
];

export const GATE_BADGES: { key: string; label: string }[] = [
  { key: 'facts_verified', label: 'Facts' },
  { key: 'script_approved', label: 'Script' },
  { key: 'publish_review', label: 'Publish' }
];

export const DEFAULT_BEATS = ['Hook', 'Context', 'Twist', 'Nepal', 'Close'];

const SERIES_COLORS = ['#00E5FF', '#875CFF', '#FFB547', '#FF404D', '#4ADE80', '#38BDF8', '#F472B6'];

export function seriesColor(series: string): string {
  let hash = 0;
  for (const char of series.toLowerCase()) {
    hash = (hash * 31 + char.charCodeAt(0)) >>> 0;
  }
  return SERIES_COLORS[hash % SERIES_COLORS.length];
}

export function seriesStyle(series: string): string {
  const color = seriesColor(series);
  return `background:${color}1F;border-color:${color}66;color:${color};`;
}

export function platformBadge(platform: string): { label: string; glyph: string } {
  const key = platform.trim().toLowerCase();
  const known: Record<string, { label: string; glyph: string }> = {
    youtube: { label: 'YouTube', glyph: '▶' },
    tiktok: { label: 'TikTok', glyph: '♪' },
    facebook: { label: 'Facebook', glyph: 'f' },
    instagram: { label: 'Instagram', glyph: '◎' },
    shorts: { label: 'Shorts', glyph: '▯' },
    reels: { label: 'Reels', glyph: '▣' }
  };
  if (known[key]) return known[key];
  const label = platform.trim() || '?';
  return { label, glyph: label.slice(0, 2).toUpperCase() };
}

export function gateActive(story: Story, key: string): boolean {
  return story.gates?.[key] === true;
}

export function platformsFromInput(value: string): string[] {
  const seen = new Set<string>();
  const result: string[] = [];
  for (const item of value.split(',')) {
    const cleaned = item.trim();
    if (cleaned && !seen.has(cleaned)) {
      seen.add(cleaned);
      result.push(cleaned);
    }
  }
  return result;
}

export function platformsToInput(platforms: string[]): string {
  return platforms.join(', ');
}

export function columnStories(stories: Story[], status: StoryStatus): Story[] {
  return stories
    .filter((story) => story.status === status)
    .sort((a, b) => b.priority - a.priority || a.title.localeCompare(b.title));
}
