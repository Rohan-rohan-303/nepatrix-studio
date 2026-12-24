<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import type { BoardColumnMeta } from '../board';
  import type { Story, StoryStatus } from '../types';
  import StoryCard from './StoryCard.svelte';

  export let column: BoardColumnMeta;
  export let stories: Story[];

  const dispatch = createEventDispatcher<{
    move: { slug: string; status: StoryStatus };
    kill: { slug: string };
    drop: { slug: string; status: StoryStatus };
  }>();

  let dragOver = false;

  function handleDragOver(event: DragEvent) {
    event.preventDefault();
    dragOver = true;
    if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
  }

  function handleDragLeave(event: DragEvent) {
    if (event.currentTarget === event.target) dragOver = false;
  }

  function handleDrop(event: DragEvent) {
    event.preventDefault();
    dragOver = false;
    const slug = event.dataTransfer?.getData('text/plain');
    if (slug) dispatch('drop', { slug, status: column.status });
  }
</script>

<section
  aria-label={`${column.label} column`}
  class="flex w-72 shrink-0 flex-col rounded-xl border bg-nep-panel/70 transition {dragOver
    ? 'border-nep-cyan/70 shadow-[0_0_0_1px_rgba(0,229,255,0.25)]'
    : 'border-nep-line'}"
  data-testid={`column-${column.status}`}
  on:dragover={handleDragOver}
  on:dragleave={handleDragLeave}
  on:drop={handleDrop}
>
  <header class="border-b border-nep-line px-3 py-2.5">
    <div class="flex items-center justify-between gap-2">
      <div class="flex items-center gap-2">
        <span class="h-2.5 w-2.5 rounded-full" style={`background:${column.accent}`}></span>
        <h2 class="text-sm font-bold uppercase tracking-wide">{column.label}</h2>
      </div>
      <span class="nep-chip text-nep-muted" title="Stories in this column">{stories.length}</span>
    </div>
    {#if column.gated && column.gate}
      <p class="mt-1 text-[10px] uppercase tracking-wider text-nep-orange/90">
        Gate: {column.gate.replace(/_/g, ' ')}
      </p>
    {/if}
  </header>

  <div class="flex min-h-[8rem] flex-col gap-2 p-2.5">
    {#if stories.length === 0}
      <p class="rounded-lg border border-dashed border-nep-line/80 p-3 text-center text-xs text-nep-muted">
        Drop a story here
      </p>
    {/if}
    {#each stories as story (story.slug)}
      <StoryCard {story} on:move on:kill />
    {/each}
  </div>
</section>
