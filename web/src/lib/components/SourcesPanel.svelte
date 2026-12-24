<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { saveFacts, saveSources } from '../api';
  import type { Source, SourceType } from '../types';

  export let slug: string;
  export let sources: Source[];
  export let facts: string;

  const dispatch = createEventDispatcher<{ changed: void }>();
  const SOURCE_TYPES: SourceType[] = ['primary', 'secondary', 'discovery'];

  let loadedKey = '';
  let localSources: Source[] = [];
  let factsText = '';

  let factsSaving = false;
  let factsError = '';
  let factsNotice = '';

  let sourcesSaving = false;
  let sourcesError = '';
  let sourcesNotice = '';

  function sync(slugValue: string, sourcesValue: Source[], factsValue: string) {
    const key = `${slugValue}|${JSON.stringify(sourcesValue)}|${factsValue}`;
    if (key === loadedKey) return;
    loadedKey = key;
    localSources = sourcesValue.map((source) => ({ ...source }));
    factsText = factsValue;
  }

  $: sync(slug, sources, facts);

  function errorText(err: unknown): string {
    return err instanceof Error ? err.message : String(err);
  }

  function addSource() {
    sourcesNotice = '';
    localSources = [
      ...localSources,
      {
        url: '',
        publisher: '',
        published_at: '',
        type: 'primary',
        verified: false,
        notes: ''
      }
    ];
  }

  function removeSource(index: number) {
    localSources = localSources.filter((_, i) => i !== index);
  }

  async function submitFacts() {
    factsError = '';
    factsNotice = '';
    factsSaving = true;
    try {
      await saveFacts(slug, factsText);
      factsNotice = 'Facts saved.';
      dispatch('changed');
    } catch (err) {
      factsError = errorText(err);
    } finally {
      factsSaving = false;
    }
  }

  async function submitSources() {
    sourcesError = '';
    sourcesNotice = '';
    sourcesSaving = true;
    try {
      const payload: Source[] = localSources.map((source) => ({
        url: source.url.trim(),
        publisher: source.publisher.trim(),
        published_at: source.published_at?.trim() || null,
        type: source.type,
        verified: source.verified,
        notes: source.notes?.trim() || null
      }));
      await saveSources(slug, payload);
      localSources = payload.map((source) => ({ ...source }));
      sourcesNotice = 'Sources saved.';
      dispatch('changed');
    } catch (err) {
      sourcesError = errorText(err);
    } finally {
      sourcesSaving = false;
    }
  }
</script>

<div class="space-y-4">
  <section class="nep-panel p-4">
    <div class="mb-3 flex flex-wrap items-start justify-between gap-2">
      <div>
        <h2 class="text-sm font-bold uppercase tracking-wider text-nep-muted">Sources</h2>
        <p class="mt-0.5 text-xs text-nep-muted">
          Primary, secondary, and discovery links backing the facts. Stored in <code>sources.json</code>.
        </p>
      </div>
      <button type="button" class="nep-button nep-button-primary" on:click={addSource}>+ Add source</button>
    </div>

    {#if localSources.length === 0}
      <p class="rounded-lg border border-dashed border-nep-line p-3 text-sm text-nep-muted">
        No sources yet. Add a link before marking facts verified.
      </p>
    {:else}
      <div class="space-y-3">
        {#each localSources as source, index (index)}
          <div class="rounded-lg border border-nep-line bg-nep-bg/40 p-3" data-testid="source-row">
            <div class="mb-2 flex items-center justify-between gap-2">
              <span class="text-xs font-semibold uppercase tracking-wider text-nep-muted">Source {index + 1}</span>
              <button
                type="button"
                class="text-xs text-nep-red hover:underline"
                aria-label={`Remove source ${index + 1}`}
                on:click={() => removeSource(index)}
              >
                Remove
              </button>
            </div>
            <div class="grid gap-3 sm:grid-cols-2">
              <div class="sm:col-span-2">
                <label class="nep-label" for={`source-url-${index}`}>URL</label>
                <input
                  id={`source-url-${index}`}
                  class="nep-input"
                  aria-label={`Source ${index + 1} URL`}
                  bind:value={source.url}
                  placeholder="https://..."
                />
              </div>
              <div>
                <label class="nep-label" for={`source-publisher-${index}`}>Publisher</label>
                <input
                  id={`source-publisher-${index}`}
                  class="nep-input"
                  aria-label={`Source ${index + 1} publisher`}
                  bind:value={source.publisher}
                />
              </div>
              <div>
                <label class="nep-label" for={`source-published-${index}`}>Published at</label>
                <input
                  id={`source-published-${index}`}
                  class="nep-input"
                  aria-label={`Source ${index + 1} published at`}
                  bind:value={source.published_at}
                  placeholder="2026-12-20"
                />
              </div>
              <div>
                <label class="nep-label" for={`source-type-${index}`}>Type</label>
                <select
                  id={`source-type-${index}`}
                  class="nep-input"
                  aria-label={`Source ${index + 1} type`}
                  bind:value={source.type}
                >
                  {#each SOURCE_TYPES as option}
                    <option value={option}>{option}</option>
                  {/each}
                </select>
              </div>
              <div class="flex items-end pb-1">
                <label class="inline-flex cursor-pointer items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    class="accent-cyan-400"
                    aria-label={`Source ${index + 1} verified`}
                    bind:checked={source.verified}
                  />
                  Verified
                </label>
              </div>
              <div class="sm:col-span-2">
                <label class="nep-label" for={`source-notes-${index}`}>Notes</label>
                <input
                  id={`source-notes-${index}`}
                  class="nep-input"
                  aria-label={`Source ${index + 1} notes`}
                  bind:value={source.notes}
                  placeholder="Why this source matters"
                />
              </div>
            </div>
          </div>
        {/each}
      </div>
    {/if}

    {#if sourcesError}
      <p class="mt-3 rounded-lg border border-nep-red/50 bg-nep-red/10 px-3 py-2 text-sm text-nep-red" role="alert">
        {sourcesError}
      </p>
    {/if}
    {#if sourcesNotice}
      <p class="mt-3 rounded-lg border border-nep-cyan/40 bg-nep-cyan/10 px-3 py-2 text-sm text-nep-cyan" role="status">
        {sourcesNotice}
      </p>
    {/if}

    <div class="mt-3 flex justify-end">
      <button type="button" class="nep-button nep-button-primary" disabled={sourcesSaving} on:click={submitSources}>
        {sourcesSaving ? 'Saving…' : 'Save sources'}
      </button>
    </div>
  </section>

  <section class="nep-panel p-4">
    <div class="mb-3">
      <h2 class="text-sm font-bold uppercase tracking-wider text-nep-muted">Facts</h2>
      <p class="mt-0.5 text-xs text-nep-muted">
        Verified fact sheet in markdown (<code>facts.md</code>). Kept separate from raw sources.
      </p>
    </div>
    <label class="nep-label" for="facts-text">Facts markdown</label>
    <textarea
      id="facts-text"
      class="nep-input min-h-[10rem] font-mono text-xs"
      bind:value={factsText}
      placeholder="# Verified facts&#10;&#10;- ..."
    ></textarea>

    {#if factsError}
      <p class="mt-3 rounded-lg border border-nep-red/50 bg-nep-red/10 px-3 py-2 text-sm text-nep-red" role="alert">
        {factsError}
      </p>
    {/if}
    {#if factsNotice}
      <p class="mt-3 rounded-lg border border-nep-cyan/40 bg-nep-cyan/10 px-3 py-2 text-sm text-nep-cyan" role="status">
        {factsNotice}
      </p>
    {/if}

    <div class="mt-3 flex justify-end">
      <button type="button" class="nep-button nep-button-primary" disabled={factsSaving} on:click={submitFacts}>
        {factsSaving ? 'Saving…' : 'Save facts'}
      </button>
    </div>
  </section>
</div>
