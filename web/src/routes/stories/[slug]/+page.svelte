<script lang="ts">
  import { invalidateAll } from '$app/navigation';
  import { seriesStyle } from '$lib/board';
  import AssemblyPanel from '$lib/components/AssemblyPanel.svelte';
  import ScriptsPanel from '$lib/components/ScriptsPanel.svelte';
  import SourcesPanel from '$lib/components/SourcesPanel.svelte';
  import StorageBar from '$lib/components/StorageBar.svelte';
  import StoryOverview from '$lib/components/StoryOverview.svelte';
  import type { PageData } from './$types';

  export let data: PageData;

  type TabId = 'overview' | 'sources' | 'scripts' | 'assembly';
  const tabs: { id: TabId; label: string }[] = [
    { id: 'overview', label: 'Overview' },
    { id: 'sources', label: 'Sources & Facts' },
    { id: 'scripts', label: 'Scripts' },
    { id: 'assembly', label: 'Assembly' }
  ];

  let tab: TabId = 'overview';

  function reload() {
    return invalidateAll();
  }
</script>

<div class="space-y-4">
  <div class="flex flex-wrap items-start justify-between gap-3">
    <div>
      <a href="/board" class="text-xs font-semibold uppercase tracking-wider text-nep-cyan hover:underline">
        ← Board
      </a>
      <div class="mt-1 flex flex-wrap items-center gap-2">
        <h1 class="text-2xl font-bold tracking-tight">{data.story.title}</h1>
        <span class="nep-chip border-nep-cyan/40 text-nep-cyan">{data.story.status}</span>
        <span class="nep-chip" style={seriesStyle(data.story.series)}>{data.story.series}</span>
      </div>
      <p class="mt-1 text-xs text-nep-muted"><code>{data.story.slug}</code></p>
    </div>
    <div class="text-right text-xs text-nep-muted">
      <div>{data.scripts.length} script {data.scripts.length === 1 ? 'version' : 'versions'}</div>
      <div>{data.sources.length} {data.sources.length === 1 ? 'source' : 'sources'}</div>
    </div>
  </div>

  <StorageBar slug={data.slug} entries={data.storageEntries} on:changed={reload} />

  <nav class="flex flex-wrap gap-1 border-b border-nep-line pb-2" aria-label="Story workspace sections">
    {#each tabs as item (item.id)}
      <button
        type="button"
        class="rounded-lg px-3 py-1.5 text-sm font-semibold transition {tab === item.id
          ? 'bg-nep-cyan/15 text-nep-cyan'
          : 'text-nep-muted hover:bg-nep-panel2 hover:text-nep-text'}"
        aria-pressed={tab === item.id}
        on:click={() => (tab = item.id)}
      >
        {item.label}
      </button>
    {/each}
  </nav>

  {#if tab === 'overview'}
    <StoryOverview story={data.story} on:changed={reload} />
  {:else if tab === 'sources'}
    <SourcesPanel slug={data.slug} sources={data.sources} facts={data.facts} on:changed={reload} />
  {:else if tab === 'scripts'}
    <ScriptsPanel slug={data.slug} scripts={data.scripts} on:changed={reload} />
  {:else}
    <AssemblyPanel slug={data.slug} />
  {/if}
</div>
