export const SSE_EVENT_TYPES = [
  'connected',
  'story.created',
  'story.updated',
  'story.moved',
  'story.script_created',
  'story.sources_updated',
  'story.facts_updated',
  'job.created',
  'job.claimed',
  'job.submitted',
  'job.failed',
  'job.reopened',
  'result.imported',
  'result.accepted',
  'result.rejected',
  'result.claims_updated',
  'assembly.built',
  'story.transcript_updated',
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
    case 'story.transcript_updated':
      return `Transcript ${String(data.version ?? '')} saved for ${String(data.slug ?? '')}`;
    case 'assembly.built':
      return `Assembly ${String(data.version ?? '')} built for ${String(data.slug ?? '')}`;
    case 'job.created':
      return `Job created: ${String(data.type ?? '')} (${String(data.id ?? '')})`;
    case 'job.claimed':
      return `Job claimed by ${String(data.runner ?? 'runner')}`;
    case 'job.submitted':
      return `Result submitted for ${String(data.id ?? '')}`;
    case 'job.failed':
      return `Job failed: ${String(data.id ?? '')}`;
    case 'job.reopened':
      return `Job reopened: ${String(data.id ?? '')}`;
    case 'result.imported':
      return data.schema_valid === false
        ? `Result imported with schema errors (${String(data.job_id ?? '')})`
        : `Result imported (${String(data.job_id ?? '')})`;
    case 'result.accepted':
      return `Result accepted (${String(data.job_id ?? '')})`;
    case 'result.rejected':
      return `Result rejected (${String(data.job_id ?? '')})`;
    case 'result.claims_updated':
      return data.verified === false
        ? `Claim marked unverified (${String(data.claim_id ?? '')})`
        : `Claim checked (${String(data.claim_id ?? '')})`;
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
