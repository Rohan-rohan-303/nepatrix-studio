<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { updateStory } from '../api';
  import { platformsFromInput, platformsToInput, seriesStyle } from '../board';
  import type { Story, StoryPatch } from '../types';

  export let story: Story;

  const dispatch = createEventDispatcher<{ changed: void }>();

  let loadedKey = '';
  let title = '';
  let series = '';
  let owner = '';
  let platforms = '';
  let priority = 0;
  let confidential = false;
  let factsVerified = false;
  let scriptApproved = false;
  let publishReview = false;

  let saving = false;
  let error = '';
  let notice = '';

  function syncStory(value: Story) {
    const key = `${value.slug}|${value.updated_at}`;
    if (key === loadedKey) return;
    loadedKey = key;
    title = value.title;
    series = value.series;
    owner = value.owner;
    platforms = platformsToInput(value.platforms);
    priority = value.priority;
    confidential = value.confidential === true;
    factsVerified = value.gates?.facts_verified === true;
    scriptApproved = value.gates?.script_approved === true;
    publishReview = value.gates?.publish_review === true;
  }

  $: syncStory(story);

  function reset() {
    loadedKey = '';
    error = '';
    notice = '';
    syncStory(story);
  }

  async function save() {
    error = '';
    notice = '';
    if (!title.trim()) {
      error = 'Title is required.';
      return;
    }
    if (!owner.trim()) {
      error = 'Owner is required.';
      return;
    }
    saving = true;
    try {
      const patch: StoryPatch = {
        title: title.trim(),
        series: series.trim() || story.series,
        owner: owner.trim(),
        priority: Number(priority) || 0,
        platforms: platformsFromInput(platforms),
        confidential,
        gates: {
          ...story.gates,
          facts_verified: factsVerified,
          script_approved: scriptApproved,
          publish_review: publishReview
        }
      };
      await updateStory(story.slug, patch);
      notice = 'Overview saved.';
      dispatch('changed');
    } catch (err) {
      error = err instanceof Error ? err.message : String(err);
    } finally {
      saving = false;
    }
  }
</script>

<div class="space-y-4">
  <div class="nep-panel p-4">
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div>
        <h2 class="text-lg font-bold">{story.title}</h2>
        <p class="mt-0.5 text-xs text-nep-muted">
          <code>{story.slug}</code> · updated {story.updated_at.replace('T', ' ').replace('Z', ' UTC')}
        </p>
      </div>
      <span class="nep-chip border-nep-cyan/40 text-nep-cyan">{story.status}</span>
    </div>
    <div class="mt-3 flex flex-wrap items-center gap-2 text-xs text-nep-muted">
      <span class="nep-chip" style={seriesStyle(story.series)}>{story.series}</span>
      <span>Owner: <strong class="text-nep-text">{story.owner}</strong></span>
      <span>Priority: <strong class="text-nep-text">{story.priority}</strong></span>
      {#if story.confidential}
        <span class="nep-chip border-nep-orange/40 text-nep-orange">Confidential</span>
      {/if}
    </div>
    {#if story.status === 'KILLED' && story.killed_reason}
      <p class="mt-3 rounded-lg border border-nep-red/40 bg-nep-red/10 px-3 py-2 text-sm text-nep-red">
        Killed: {story.killed_reason}
      </p>
    {/if}
  </div>

  <form class="nep-panel space-y-4 p-4" on:submit|preventDefault={save}>
    <div>
      <h2 class="text-sm font-bold uppercase tracking-wider text-nep-muted">Overview &amp; gates</h2>
      <p class="mt-0.5 text-xs text-nep-muted">
        Gates are strict booleans: checking one here approves the matching board transition.
      </p>
    </div>

    <div class="grid gap-3 sm:grid-cols-2">
      <div class="sm:col-span-2">
        <label class="nep-label" for="overview-title">Title</label>
        <input id="overview-title" class="nep-input" bind:value={title} />
      </div>
      <div>
        <label class="nep-label" for="overview-series">Series</label>
        <input id="overview-series" class="nep-input" bind:value={series} />
      </div>
      <div>
        <label class="nep-label" for="overview-owner">Owner</label>
        <input id="overview-owner" class="nep-input" bind:value={owner} />
      </div>
      <div>
        <label class="nep-label" for="overview-platforms">Platforms (comma separated)</label>
        <input id="overview-platforms" class="nep-input" bind:value={platforms} placeholder="youtube, tiktok" />
      </div>
      <div>
        <label class="nep-label" for="overview-priority">Priority</label>
        <input id="overview-priority" class="nep-input" type="number" bind:value={priority} />
      </div>
    </div>

    <fieldset class="rounded-lg border border-nep-line bg-nep-bg/40 p-3">
      <legend class="px-1 text-xs font-semibold uppercase tracking-wider text-nep-muted">Gates</legend>
      <div class="grid gap-2 sm:grid-cols-3">
        <label class="flex cursor-pointer items-start gap-2 rounded-lg border border-nep-line p-2 text-sm hover:border-nep-cyan/50">
          <input type="checkbox" class="mt-0.5 accent-cyan-400" bind:checked={factsVerified} aria-label="Facts verified" />
          <span>
            <span class="block font-semibold">Facts verified</span>
            <span class="block text-xs text-nep-muted">Unlocks Scripting</span>
          </span>
        </label>
        <label class="flex cursor-pointer items-start gap-2 rounded-lg border border-nep-line p-2 text-sm hover:border-nep-cyan/50">
          <input type="checkbox" class="mt-0.5 accent-cyan-400" bind:checked={scriptApproved} aria-label="Script approved" />
          <span>
            <span class="block font-semibold">Script approved</span>
            <span class="block text-xs text-nep-muted">Unlocks Recording</span>
          </span>
        </label>
        <label class="flex cursor-pointer items-start gap-2 rounded-lg border border-nep-line p-2 text-sm hover:border-nep-cyan/50">
          <input type="checkbox" class="mt-0.5 accent-cyan-400" bind:checked={publishReview} aria-label="Publish review" />
          <span>
            <span class="block font-semibold">Publish review</span>
            <span class="block text-xs text-nep-muted">Unlocks Ready</span>
          </span>
        </label>
      </div>
    </fieldset>

    <label class="inline-flex cursor-pointer items-center gap-2 text-sm">
      <input type="checkbox" class="accent-cyan-400" bind:checked={confidential} />
      Confidential story
    </label>

    {#if error}
      <p class="rounded-lg border border-nep-red/50 bg-nep-red/10 px-3 py-2 text-sm text-nep-red" role="alert">
        {error}
      </p>
    {/if}
    {#if notice}
      <p class="rounded-lg border border-nep-cyan/40 bg-nep-cyan/10 px-3 py-2 text-sm text-nep-cyan" role="status">
        {notice}
      </p>
    {/if}

    <div class="flex flex-wrap justify-end gap-2">
      <button type="button" class="nep-button" on:click={reset} disabled={saving}>Reset</button>
      <button type="submit" class="nep-button nep-button-primary" disabled={saving}>
        {saving ? 'Saving…' : 'Save changes'}
      </button>
    </div>
  </form>
</div>
