import { getJobs, getStories } from '$lib/api';
import type { PageLoad } from './$types';

export const load: PageLoad = async () => {
  const [jobs, stories] = await Promise.all([getJobs(), getStories()]);
  return { jobs, stories };
};
