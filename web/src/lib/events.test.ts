import { describe, expect, it } from 'vitest';
import { SSE_EVENT_TYPES, describeEvent } from './events';

describe('SSE event descriptions', () => {
  it('lists the event types emitted by the API', () => {
    expect(SSE_EVENT_TYPES).toContain('connected');
    expect(SSE_EVENT_TYPES).toContain('story.moved');
    expect(SSE_EVENT_TYPES).toContain('storage.push');
    expect(SSE_EVENT_TYPES).toContain('sync.completed');
  });

  it('describes story, storage, and sync events', () => {
    expect(describeEvent('connected', {})).toBeNull();
    expect(describeEvent('story.created', { slug: 'momo' })).toContain('momo');
    expect(describeEvent('story.moved', { slug: 'momo', from_status: 'IDEA', to_status: 'SCRIPTING' })).toBe(
      'Moved momo: IDEA → SCRIPTING'
    );
    expect(describeEvent('story.script_created', { slug: 'momo', version: 'v2' })).toContain('v2');
    expect(describeEvent('storage.push', { ok: true, paths: ['a', 'b'] })).toBe(
      'Storage push finished (2 paths)'
    );
    expect(describeEvent('storage.offload', { ok: false, error: 'pinned' })).toContain('pinned');
    expect(describeEvent('sync.completed', { entries: 3, results: 2 })).toContain('3 assets, 2 results');
    expect(describeEvent('sync.failed', { error: 'dirty tree' })).toContain('dirty tree');
    expect(
      describeEvent('story.transcript_updated', { slug: 'momo', version: 'v2' })
    ).toContain('Transcript v2 saved for momo');
    expect(
      describeEvent('assembly.built', { slug: 'momo', version: 'v3' })
    ).toContain('Assembly v3 built for momo');
    expect(describeEvent('something.else', {})).toBe('Event: something.else');
  });
});
