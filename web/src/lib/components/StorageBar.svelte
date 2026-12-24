<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { storageAction } from '../api';
  import { formatBytes } from '../format';
  import type { StorageAction, StorageEntry } from '../types';
  import Modal from './Modal.svelte';

  export let slug: string;
  export let entries: StorageEntry[];

  const dispatch = createEventDispatcher<{ changed: void }>();

  let error = '';
  let notice = '';
  let busy: StorageAction | '' = '';
  let showOffload = false;
  let offloadError = '';

  $: hot = entries.filter((entry) => entry.state === 'local');
  $: warm = entries.filter((entry) => entry.state === 'warm');
  $: cold = entries.filter((entry) => entry.state === 'cold');
  $: other = entries.filter((entry) => !['local', 'warm', 'cold'].includes(entry.state));
  $: total = entries.length;
  $: totalBytes = entries.reduce((sum, entry) => sum + (Number(entry.size) || 0), 0);
  $: localEntries = entries.filter(
    (entry) => entry.state === 'local' || entry.state === 'warm' || entry.local_exists
  );
  $: pullable = entries.filter(
    (entry) => entry.state === 'cold' || entry.state === 'missing' || entry.local_exists === false
  );
  $: allPinned = entries.length > 0 && entries.every((entry) => entry.pinned);

  function pct(count: number): string {
    return total > 0 ? `${(count / total) * 100}%` : '0%';
  }

  function errorText(err: unknown): string {
    return err instanceof Error ? err.message : String(err);
  }

  function stateLabel(state: string): string {
    if (state === 'local') return 'Hot';
    if (state === 'warm') return 'Warm';
    if (state === 'cold') return 'Cold';
    if (state === 'missing') return 'Missing';
    if (state === 'corrupt') return 'Corrupt';
    return state;
  }

  async function run(action: StorageAction) {
    error = '';
    notice = '';
    busy = action;
    try {
      await storageAction(action, { story: slug });
      notice = `${action} completed for this story.`;
      dispatch('changed');
    } catch (err) {
      error = errorText(err);
    } finally {
      busy = '';
    }
  }

  function openOffload() {
    offloadError = '';
    showOffload = true;
  }

  async function confirmOffload() {
    offloadError = '';
    busy = 'offload';
    try {
      await storageAction('offload', { story: slug });
      showOffload = false;
      notice = 'Offloaded local copies for this story.';
      dispatch('changed');
    } catch (err) {
      offloadError = errorText(err);
    } finally {
      busy = '';
    }
  }
</script>

<section class="nep-panel p-4" aria-label="Story storage">
  <div class="flex flex-wrap items-start justify-between gap-3">
    <div>
      <h2 class="text-sm font-bold uppercase tracking-wider text-nep-muted">Storage</h2>
      <p class="mt-0.5 text-xs text-nep-muted">
        Hot = local only · Warm = local + remote · Cold = remote only
      </p>
    </div>
    <div class="text-right text-xs text-nep-muted">
      <span class="font-semibold text-nep-text">{total}</span> assets ·
      <span class="font-semibold text-nep-text">{formatBytes(totalBytes)}</span>
    </div>
  </div>

  {#if error}
    <div class="mt-3 flex items-start justify-between gap-2 rounded-lg border border-nep-red/50 bg-nep-red/10 px-3 py-2 text-sm text-nep-red" role="alert">
      <span>{error}</span>
      <button type="button" class="text-xs underline" on:click={() => (error = '')}>Dismiss</button>
    </div>
  {/if}
  {#if notice}
    <div class="mt-3 rounded-lg border border-nep-cyan/40 bg-nep-cyan/10 px-3 py-2 text-sm text-nep-cyan" role="status">
      {notice}
    </div>
  {/if}

  <div class="mt-3">
    <div
      class="flex h-3 overflow-hidden rounded-full border border-nep-line bg-nep-bg"
      role="img"
      aria-label={`Storage mix: ${hot.length} hot, ${warm.length} warm, ${cold.length} cold`}
    >
      {#if hot.length > 0}
        <div style={`width:${pct(hot.length)};background:#00E5FF`} title="Hot (local only)"></div>
      {/if}
      {#if warm.length > 0}
        <div style={`width:${pct(warm.length)};background:#875CFF`} title="Warm (local + remote)"></div>
      {/if}
      {#if cold.length > 0}
        <div style={`width:${pct(cold.length)};background:#2D4263`} title="Cold (remote only)"></div>
      {/if}
      {#if other.length > 0}
        <div style={`width:${pct(other.length)};background:#FF404D`} title="Needs attention"></div>
      {/if}
    </div>
    <div class="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-nep-muted">
      <span><span class="mr-1 inline-block h-2 w-2 rounded-full bg-nep-cyan"></span>Hot {hot.length}</span>
      <span><span class="mr-1 inline-block h-2 w-2 rounded-full bg-nep-purple"></span>Warm {warm.length}</span>
      <span><span class="mr-1 inline-block h-2 w-2 rounded-full bg-[#2D4263]"></span>Cold {cold.length}</span>
      {#if other.length > 0}
        <span class="text-nep-red"><span class="mr-1 inline-block h-2 w-2 rounded-full bg-nep-red"></span>Needs attention {other.length}</span>
      {/if}
    </div>
  </div>

  <div class="mt-4 flex flex-wrap gap-2">
    <button
      type="button"
      class="nep-button nep-button-primary"
      disabled={busy !== '' || pullable.length === 0}
      title={pullable.length === 0 ? 'Nothing cold to pull' : 'Pull cold assets back to local disk'}
      on:click={() => run('pull')}
    >
      {busy === 'pull' ? 'Pulling…' : 'Pull'}
    </button>
    <button
      type="button"
      class="nep-button"
      disabled={busy !== '' || localEntries.length === 0}
      title={localEntries.length === 0 ? 'No local copies to offload' : 'Preview and offload local copies'}
      on:click={openOffload}
    >
      Offload
    </button>
    <button
      type="button"
      class="nep-button"
      disabled={busy !== '' || entries.length === 0}
      title={allPinned ? 'Unpin all assets for this story' : 'Pin all assets for this story'}
      on:click={() => run(allPinned ? 'unpin' : 'pin')}
    >
      {busy === 'pin' || busy === 'unpin'
        ? 'Updating pin…'
        : allPinned
          ? 'Unpin all'
          : 'Pin all'}
    </button>
  </div>

  {#if entries.length === 0}
    <p class="mt-4 rounded-lg border border-dashed border-nep-line p-3 text-xs text-nep-muted">
      No manifest assets are stored under <code>stories/{slug}/</code> yet.
    </p>
  {:else}
    <ul class="mt-4 divide-y divide-nep-line/70 border-t border-nep-line/70 pt-2">
      {#each entries as entry (entry.sha256 + entry.path)}
        <li class="flex flex-wrap items-center gap-x-3 gap-y-1 py-2 text-xs">
          <span class="min-w-0 flex-1 truncate font-mono text-nep-muted" title={entry.path}>{entry.path}</span>
          <span
            class="nep-chip {entry.state === 'local'
              ? 'border-nep-cyan/40 text-nep-cyan'
              : entry.state === 'warm'
                ? 'border-nep-purple/40 text-nep-purple'
                : entry.state === 'cold'
                  ? 'text-nep-muted'
                  : 'border-nep-red/40 text-nep-red'}"
          >
            {stateLabel(entry.state)}
          </span>
          <span class="w-20 text-right text-nep-muted">{formatBytes(entry.size)}</span>
          {#if entry.pinned}
            <span title="Pinned" aria-label="Pinned">📌</span>
          {/if}
          {#if entry.locked_by}
            <span title={`Locked by ${entry.locked_by}`} aria-label={`Locked by ${entry.locked_by}`}>🔒</span>
          {/if}
          {#if entry.missing_local}
            <span class="text-nep-orange" title="Local copy is missing">local missing</span>
          {/if}
        </li>
      {/each}
    </ul>
  {/if}
</section>

{#if showOffload}
  <Modal title="Offload local copies?" on:close={() => (showOffload = false)}>
    <div class="space-y-3">
      <p class="text-sm text-nep-muted">
        This pushes and verifies each local blob on the remote archive, then deletes the
        local copy. Pinned or locked blobs are refused by the API and left untouched.
      </p>
      <ul class="max-h-56 space-y-1 overflow-y-auto rounded-lg border border-nep-line bg-nep-bg/60 p-3 text-xs">
        {#each localEntries as entry (entry.sha256 + entry.path)}
          <li class="flex items-center justify-between gap-2">
            <span class="min-w-0 flex-1 truncate font-mono" title={entry.path}>{entry.path}</span>
            <span class="text-nep-muted">{stateLabel(entry.state)} · {formatBytes(entry.size)}</span>
          </li>
        {/each}
      </ul>
      {#if offloadError}
        <p class="rounded-lg border border-nep-red/50 bg-nep-red/10 px-3 py-2 text-sm text-nep-red" role="alert">
          {offloadError}
        </p>
      {/if}
      <div class="flex justify-end gap-2">
        <button type="button" class="nep-button" on:click={() => (showOffload = false)}>Cancel</button>
        <button
          type="button"
          class="nep-button nep-button-primary"
          disabled={busy !== ''}
          on:click={confirmOffload}
        >
          {busy === 'offload' ? 'Offloading…' : 'Confirm offload'}
        </button>
      </div>
    </div>
  </Modal>
{/if}
