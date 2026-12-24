export const SSE_EVENT_TYPES = [
  'connected',
  'story.created',
  'story.updated',
  'story.moved',
  'story.script_created',
  'story.sources_updated',
  'story.facts_updated',
  'storage.push',
  'storage.pull',
  'storage.offload',
  'storage.pin',
  'storage.unpin',
  'storage.lock',
  'storage.unlock',
  'sync.completed',
  'sync.failed'
];

export function describeEvent(type: string, data: Record<string, unknown>): string | null {
  switch (type) {
    case 'connected':
      return null;
    case 'story.created':
      return `Story created: ${String(data.slug ?? '')}`;
    case 'story.updated':
      return `Story updated: ${String(data.slug ?? '')}`;
    case 'story.moved':
      return `Moved ${String(data.slug ?? '')}: ${String(data.from_status ?? '?')} → ${String(data.to_status ?? '?')}`;
    case 'story.script_created':
      return `Script ${String(data.version ?? '')} saved for ${String(data.slug ?? '')}`;
    case 'story.sources_updated':
      return `Sources updated for ${String(data.slug ?? '')}`;
    case 'story.facts_updated':
      return `Facts updated for ${String(data.slug ?? '')}`;
    case 'sync.completed':
      return `Sync completed (${String(data.entries ?? 0)} assets, ${String(data.results ?? 0)} results)`;
    case 'sync.failed':
      return `Sync failed: ${String(data.error ?? 'unknown error')}`;
    default:
      break;
  }
  if (type.startsWith('storage.')) {
    const action = data.operation ?? type.slice('storage.'.length);
    if (data.ok === false) {
      return `Storage ${String(action)} failed: ${String(data.error ?? 'see details')}`;
    }
    const paths = Array.isArray(data.paths) ? data.paths.length : 0;
    return `Storage ${String(action)} finished (${paths} path${paths === 1 ? '' : 's'})`;
  }
  return `Event: ${type}`;
}
