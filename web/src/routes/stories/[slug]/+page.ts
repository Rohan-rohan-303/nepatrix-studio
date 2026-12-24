import { getScripts, getSources, getStorageStatus, getStory } from '$lib/api';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ params }) => {
  const [story, scripts, sourcePayload, storage] = await Promise.all([
    getStory(params.slug),
    getScripts(params.slug),
    getSources(params.slug),
    getStorageStatus()
  ]);
  const prefix = `stories/${params.slug}/`;
  return {
    slug: params.slug,
    story,
    scripts,
    sources: sourcePayload.sources,
    facts: sourcePayload.facts,
    storageEntries: storage.entries.filter((entry) => entry.path.startsWith(prefix))
  };
};
