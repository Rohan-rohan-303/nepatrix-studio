<script lang="ts">
  import { BOARD_COLUMNS, columnStories, platformsFromInput } from '../board';
  import { createStory, moveStory } from '../api';
  import type { Story, StoryStatus } from '../types';
  import BoardColumn from './BoardColumn.svelte';
  import Modal from './Modal.svelte';

  export let stories: Story[];
  export let reload: () => Promise<void> | void;

  let errorMessage = '';
  let notice = '';
  let showNew = false;
  let busy = false;

  let slug = '';
  let title = '';
  let series = 'labs';
  let platforms = '';
  let priority = 0;
  let formError = '';

  let killTarget: Story | null = null;
  let killReason = '';
  let killError = '';

  function errorText(error: unknown): string {
    return error instanceof Error ? error.message : String(error);
  }

  function openNewStory() {
    slug = '';
    title = '';
    series = 'labs';
    platforms = '';
    priority = 0;
    formError = '';
    showNew = true;
  }

  async function handleCreate(event: SubmitEvent) {
    event.preventDefault();
    formError = '';
    busy = true;
    try {
      await createStory({
        slug: slug.trim(),
        title: title.trim(),
        series: series.trim() || 'default',
        priority: Number(priority) || 0,
        platforms: platformsFromInput(platforms)
      });
      showNew = false;
      notice = `Story created: ${slug.trim()}`;
      await reload();
    } catch (error) {
      formError = errorText(error);
    } finally {
      busy = false;
    }
  }

  async function runMove(slugValue: string, status: StoryStatus, reason?: string) {
    errorMessage = '';
    notice = '';
    busy = true;
    try {
      await moveStory(slugValue, status, reason);
      notice = `Moved ${slugValue} to ${status}`;
      await reload();
    } catch (error) {
      errorMessage = errorText(error);
    } finally {
      busy = false;
    }
  }

  function handleCardMove(event: CustomEvent<{ slug: string; status: StoryStatus }>) {
    runMove(event.detail.slug, event.detail.status);
  }

  function openKill(story: Story) {
    killTarget = story;
    killReason = '';
    killError = '';
  }

  function handleCardKill(event: CustomEvent<{ slug: string }>) {
    const story = stories.find((item) => item.slug === event.detail.slug);
    if (story) openKill(story);
  }

  function handleDrop(event: CustomEvent<{ slug: string; status: StoryStatus }>) {
    const story = stories.find((item) => item.slug === event.detail.slug);
    if (!story || story.status === event.detail.status) return;
    if (event.detail.status === 'KILLED') {
      openKill(story);
      return;
    }
    runMove(story.slug, event.detail.status);
  }

  async function confirmKill() {
    if (!killTarget) return;
    const reason = killReason.trim();
    if (!reason) {
      killError = 'A reason is required to kill a story.';
      return;
    }
    const target = killTarget;
    killError = '';
    busy = true;
    try {
      await moveStory(target.slug, 'KILLED', reason);
      killTarget = null;
      notice = `Killed ${target.slug}`;
      await reload();
    } catch (error) {
      killError = errorText(error);
    } finally {
      busy = false;
    }
  }
</script>

<div class="space-y-4">
  <div class="flex flex-wrap items-end justify-between gap-3">
    <div>
      <h1 class="text-2xl font-bold tracking-tight">Board</h1>
      <p class="mt-0.5 text-sm text-nep-muted">
        {stories.length} {stories.length === 1 ? 'story' : 'stories'} across the workflow.
        Drag cards or use the move menu; gated columns explain blocked moves.
      </p>
    </div>
    <div class="flex items-center gap-2">
      <button type="button" class="nep-button" on:click={() => reload()}>Refresh</button>
      <button type="button" class="nep-button nep-button-primary" on:click={openNewStory}>
        + New story
      </button>
    </div>
  </div>

  {#if errorMessage}
    <div class="flex items-start justify-between gap-3 rounded-lg border border-nep-red/50 bg-nep-red/10 px-3 py-2 text-sm text-nep-red" role="alert">
      <span>{errorMessage}</span>
      <button type="button" class="text-xs underline" on:click={() => (errorMessage = '')}>Dismiss</button>
    </div>
  {/if}

  {#if notice}
    <div class="flex items-start justify-between gap-3 rounded-lg border border-nep-cyan/40 bg-nep-cyan/10 px-3 py-2 text-sm text-nep-cyan" role="status">
      <span>{notice}</span>
      <button type="button" class="text-xs underline" on:click={() => (notice = '')}>Dismiss</button>
    </div>
  {/if}

  <div class="flex gap-3 overflow-x-auto pb-4" data-testid="board-columns">
    {#each BOARD_COLUMNS as column (column.status)}
      <BoardColumn
        {column}
        stories={columnStories(stories, column.status)}
        on:move={handleCardMove}
        on:kill={handleCardKill}
        on:drop={handleDrop}
      />
    {/each}
  </div>
</div>

{#if showNew}
  <Modal title="New story" on:close={() => (showNew = false)}>
    <form class="space-y-3" on:submit={handleCreate}>
      <div class="grid gap-3 sm:grid-cols-2">
        <div>
          <label class="nep-label" for="new-story-slug">Slug</label>
          <input id="new-story-slug" class="nep-input" bind:value={slug} placeholder="2026-12-momo-ad" required />
        </div>
        <div>
          <label class="nep-label" for="new-story-series">Series</label>
          <input id="new-story-series" class="nep-input" bind:value={series} placeholder="labs" />
        </div>
      </div>
      <div>
        <label class="nep-label" for="new-story-title">Title</label>
        <input id="new-story-title" class="nep-input" bind:value={title} placeholder="Momo ad" required />
      </div>
      <div class="grid gap-3 sm:grid-cols-2">
        <div>
          <label class="nep-label" for="new-story-platforms">Platforms (comma separated)</label>
          <input id="new-story-platforms" class="nep-input" bind:value={platforms} placeholder="youtube, tiktok" />
        </div>
        <div>
          <label class="nep-label" for="new-story-priority">Priority</label>
          <input id="new-story-priority" class="nep-input" type="number" min="0" bind:value={priority} />
        </div>
      </div>
      {#if formError}
        <p class="rounded-lg border border-nep-red/50 bg-nep-red/10 px-3 py-2 text-sm text-nep-red" role="alert">{formError}</p>
      {/if}
      <div class="flex justify-end gap-2 pt-1">
        <button type="button" class="nep-button" on:click={() => (showNew = false)}>Cancel</button>
        <button type="submit" class="nep-button nep-button-primary" disabled={busy}>
          {busy ? 'Creating…' : 'Create story'}
        </button>
      </div>
    </form>
  </Modal>
{/if}

{#if killTarget}
  <Modal title="Kill story" on:close={() => (killTarget = null)}>
    <div class="space-y-3">
      <p class="text-sm text-nep-muted">
        Killing <strong class="text-nep-text">{killTarget.title}</strong> moves it to KILLED.
        It stays in the repo with the reason recorded.
      </p>
      <div>
        <label class="nep-label" for="kill-reason">Reason</label>
        <textarea id="kill-reason" class="nep-input min-h-[5rem]" bind:value={killReason} placeholder="Why is this story being killed?"></textarea>
      </div>
      {#if killError}
        <p class="rounded-lg border border-nep-red/50 bg-nep-red/10 px-3 py-2 text-sm text-nep-red" role="alert">{killError}</p>
      {/if}
      <div class="flex justify-end gap-2">
        <button type="button" class="nep-button" on:click={() => (killTarget = null)}>Cancel</button>
        <button type="button" class="nep-button nep-button-danger" disabled={busy} on:click={confirmKill}>
          {busy ? 'Killing…' : 'Confirm kill'}
        </button>
      </div>
    </div>
  </Modal>
{/if}
