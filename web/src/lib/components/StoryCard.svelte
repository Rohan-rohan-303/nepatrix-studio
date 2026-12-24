<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { STATUSES, platformBadge, seriesStyle } from '../board';
  import type { Story, StoryStatus } from '../types';
  import GateBadges from './GateBadges.svelte';

  export let story: Story;

  const dispatch = createEventDispatcher<{
    move: { slug: string; status: StoryStatus };
    kill: { slug: string };
  }>();

  function handleSelect(event: Event) {
    const select = event.currentTarget as HTMLSelectElement;
    const target = select.value as StoryStatus;
    select.value = story.status;
    if (target === story.status) return;
    if (target === 'KILLED') {
      dispatch('kill', { slug: story.slug });
      return;
    }
    dispatch('move', { slug: story.slug, status: target });
  }

  function handleDragStart(event: DragEvent) {
    if (event.dataTransfer) {
      event.dataTransfer.setData('text/plain', story.slug);
      event.dataTransfer.effectAllowed = 'move';
    }
  }
</script>

<article
  class="rounded-lg border border-nep-line bg-nep-panel2 p-3 shadow-sm transition hover:border-nep-cyan/50"
  draggable={true}
  on:dragstart={handleDragStart}
  data-testid="story-card"
  data-slug={story.slug}
>
  <div class="mb-2 flex items-start justify-between gap-2">
    <a
      class="text-sm font-bold leading-snug text-nep-text hover:text-nep-cyan"
      href={`/stories/${encodeURIComponent(story.slug)}`}
      title={`Open ${story.title}`}
    >
      {story.title}
    </a>
    {#if story.priority > 0}
      <span class="nep-chip border-nep-orange/40 text-nep-orange" title="Priority">
        P{story.priority}
      </span>
    {/if}
  </div>

  <div class="mb-2 flex flex-wrap items-center gap-1.5">
    <span class="nep-chip" style={seriesStyle(story.series)}>{story.series}</span>
    {#each story.platforms as platform}
      {@const badge = platformBadge(platform)}
      <span class="nep-chip text-nep-muted" title={badge.label}>
        <span aria-hidden="true">{badge.glyph}</span>
        {badge.label}
      </span>
    {/each}
  </div>

  <div class="mb-3">
    <GateBadges {story} compact />
  </div>

  {#if story.status === 'KILLED' && story.killed_reason}
    <p class="mb-2 text-xs text-nep-red">Killed: {story.killed_reason}</p>
  {/if}

  <div class="flex items-center gap-2">
    <label class="sr-only" for={`move-${story.slug}`}>Move {story.title}</label>
    <select
      id={`move-${story.slug}`}
      class="nep-input !py-1 text-xs"
      aria-label={`Move ${story.title}`}
      value={story.status}
      on:change={handleSelect}
    >
      {#each STATUSES as status}
        <option value={status}>{status}</option>
      {/each}
    </select>
    {#if story.status !== 'KILLED'}
      <button
        type="button"
        class="nep-button nep-button-danger px-2 py-1 text-[11px]"
        on:click={() => dispatch('kill', { slug: story.slug })}
      >
        Kill
      </button>
    {/if}
  </div>
</article>
