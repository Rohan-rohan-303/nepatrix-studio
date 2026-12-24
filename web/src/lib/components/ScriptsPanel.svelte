<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { createScript, getScriptDiff } from '../api';
  import { DEFAULT_BEATS } from '../board';
  import { estimateDuration, formatDuration, wordCount } from '../format';
  import type { Script, ScriptBeat, ScriptDiff as ScriptDiffResult, ScriptVersion } from '../types';
  import ScriptDiff from './ScriptDiff.svelte';

  export let slug: string;
  export let scripts: ScriptVersion[];

  const dispatch = createEventDispatcher<{ changed: void }>();

  let versionsSignature = '';
  let selectedA = '';
  let selectedB = '';

  let diff: ScriptDiffResult | null = null;
  let diffLoading = false;
  let diffError = '';

  let platform = 'tiktok';
  let language = 'ne';
  let hook = '';
  let text = '';
  let basedOn = '';
  let beats: ScriptBeat[] = DEFAULT_BEATS.map((name) => ({ name, text: '' }));

  let saving = false;
  let saveError = '';
  let saveNotice = '';

  $: words = wordCount(text);
  $: duration = estimateDuration(words);

  $: {
    const signature = scripts.map((item) => item.version).join(',');
    if (signature !== versionsSignature) {
      versionsSignature = signature;
      const versions = scripts.map((item) => item.version);
      selectedA = versions.length > 1 ? versions[versions.length - 2] : (versions[0] ?? '');
      selectedB = versions[versions.length - 1] ?? '';
      diff = null;
      diffError = '';
    }
  }

  function errorText(err: unknown): string {
    return err instanceof Error ? err.message : String(err);
  }

  function beatsFromScript(script: Script): ScriptBeat[] {
    const byName = new Map(script.beats.map((beat) => [beat.name, beat.text]));
    const result = DEFAULT_BEATS.map((name) => ({ name, text: byName.get(name) ?? '' }));
    for (const beat of script.beats) {
      if (!DEFAULT_BEATS.includes(beat.name)) {
        result.push({ name: beat.name, text: beat.text });
      }
    }
    return result;
  }

  function loadVersion(item: ScriptVersion) {
    platform = item.script.platform;
    language = item.script.language;
    hook = item.script.hook;
    text = item.script.text;
    basedOn = item.script.based_on ?? '';
    beats = beatsFromScript(item.script);
    saveError = '';
    saveNotice = `Loaded ${item.version} into the editor.`;
  }

  function startBlank() {
    platform = 'tiktok';
    language = 'ne';
    hook = '';
    text = '';
    basedOn = '';
    beats = DEFAULT_BEATS.map((name) => ({ name, text: '' }));
    saveError = '';
    saveNotice = '';
  }

  async function runDiff() {
    diffError = '';
    if (!selectedA || !selectedB) {
      diff = null;
      diffError = 'Choose two versions to compare.';
      return;
    }
    diffLoading = true;
    try {
      diff = await getScriptDiff(slug, selectedA, selectedB);
    } catch (err) {
      diff = null;
      diffError = errorText(err);
    } finally {
      diffLoading = false;
    }
  }

  async function submit(event: SubmitEvent) {
    event.preventDefault();
    saveError = '';
    saveNotice = '';
    saving = true;
    try {
      const result = await createScript(slug, {
        platform: platform.trim(),
        language: language.trim() || 'ne',
        hook,
        beats: beats.map((beat) => ({ name: beat.name, text: beat.text })),
        text,
        based_on: basedOn.trim() || null
      });
      saveNotice = `Saved ${result.version} of the script.`;
      dispatch('changed');
    } catch (err) {
      saveError = errorText(err);
    } finally {
      saving = false;
    }
  }
</script>

<div class="space-y-4">
  <section class="nep-panel p-4">
    <div class="mb-3 flex flex-wrap items-start justify-between gap-2">
      <div>
        <h2 class="text-sm font-bold uppercase tracking-wider text-nep-muted">Scripts</h2>
        <p class="mt-0.5 text-xs text-nep-muted">
          Every save creates a new immutable version under <code>scripts/script.vN.json</code>.
        </p>
      </div>
      <button type="button" class="nep-button" on:click={startBlank}>Start blank editor</button>
    </div>

    {#if scripts.length === 0}
      <p class="rounded-lg border border-dashed border-nep-line p-3 text-sm text-nep-muted">
        No script versions yet. Write the first draft in the editor below.
      </p>
    {:else}
      <div class="grid gap-3 md:grid-cols-2">
        {#each scripts as item (item.version)}
          <article class="rounded-lg border border-nep-line bg-nep-bg/40 p-3" data-testid="script-version">
            <div class="mb-2 flex flex-wrap items-center justify-between gap-2">
              <span class="nep-chip border-nep-purple/40 text-nep-purple">{item.version}</span>
              <span class="text-xs text-nep-muted">{item.script.platform} · {item.script.language}</span>
            </div>
            {#if item.script.hook}
              <p class="text-sm font-semibold">{item.script.hook}</p>
            {/if}
            <p class="mt-1 line-clamp-2 text-xs text-nep-muted">{item.script.text}</p>
            <div class="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-nep-muted">
              <span>{item.script.word_count} words</span>
              <span>~{formatDuration(item.script.est_duration)}</span>
              {#if item.script.based_on}
                <span>based on {item.script.based_on}</span>
              {/if}
            </div>
            <button type="button" class="nep-button mt-3 px-2 py-1 text-xs" on:click={() => loadVersion(item)}>
              Load {item.version} into editor
            </button>
          </article>
        {/each}
      </div>
    {/if}
  </section>

  <section class="nep-panel p-4">
    <h2 class="text-sm font-bold uppercase tracking-wider text-nep-muted">Version diff</h2>
    <div class="mt-3 grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
      <div>
        <label class="nep-label" for="diff-a">Base version</label>
        <select id="diff-a" class="nep-input" bind:value={selectedA} disabled={scripts.length === 0}>
          {#each scripts as item (item.version)}
            <option value={item.version}>{item.version}</option>
          {/each}
        </select>
      </div>
      <div>
        <label class="nep-label" for="diff-b">Compare version</label>
        <select id="diff-b" class="nep-input" bind:value={selectedB} disabled={scripts.length === 0}>
          {#each scripts as item (item.version)}
            <option value={item.version}>{item.version}</option>
          {/each}
        </select>
      </div>
      <button
        type="button"
        class="nep-button nep-button-primary"
        disabled={scripts.length === 0 || diffLoading}
        on:click={runDiff}
      >
        {diffLoading ? 'Comparing…' : 'Compare'}
      </button>
    </div>
    <div class="mt-3">
      <ScriptDiff {diff} loading={diffLoading} error={diffError} />
    </div>
  </section>

  <form class="nep-panel space-y-3 p-4" on:submit={submit}>
    <div class="flex flex-wrap items-start justify-between gap-2">
      <div>
        <h2 class="text-sm font-bold uppercase tracking-wider text-nep-muted">New script version</h2>
        <p class="mt-0.5 text-xs text-nep-muted">
          Edit a draft (load a version or start blank), then save it as the next version.
        </p>
      </div>
      <div class="text-right text-xs text-nep-muted">
        <span class="font-semibold text-nep-text">{words}</span> words ·
        <span class="font-semibold text-nep-text">~{formatDuration(duration)}</span>
      </div>
    </div>

    <div class="grid gap-3 sm:grid-cols-2">
      <div>
        <label class="nep-label" for="script-platform">Platform</label>
        <input id="script-platform" class="nep-input" bind:value={platform} placeholder="tiktok" />
      </div>
      <div>
        <label class="nep-label" for="script-language">Language</label>
        <input id="script-language" class="nep-input" bind:value={language} placeholder="ne" />
      </div>
    </div>

    <div>
      <label class="nep-label" for="script-hook">Hook</label>
      <textarea id="script-hook" class="nep-input min-h-[3.5rem]" bind:value={hook} placeholder="Opening line that stops the scroll"></textarea>
    </div>

    <fieldset class="rounded-lg border border-nep-line bg-nep-bg/40 p-3">
      <legend class="px-1 text-xs font-semibold uppercase tracking-wider text-nep-muted">Beats</legend>
      <div class="space-y-2">
        {#each beats as beat, index (beat.name)}
          <div>
            <label class="nep-label" for={`script-beat-${index}`}>Beat {beat.name}</label>
            <textarea
              id={`script-beat-${index}`}
              class="nep-input min-h-[3rem]"
              aria-label={`Beat ${beat.name}`}
              bind:value={beat.text}
            ></textarea>
          </div>
        {/each}
      </div>
    </fieldset>

    <div>
      <label class="nep-label" for="script-text">Script text</label>
      <textarea
        id="script-text"
        class="nep-input min-h-[8rem]"
        bind:value={text}
        placeholder="Full voice-over / narration text"
        required
      ></textarea>
      <p class="mt-1 text-[11px] text-nep-muted">Word count and duration are computed from script text at 2.5 words/second.</p>
    </div>

    <div>
      <label class="nep-label" for="script-based-on">Based on (optional)</label>
      <input id="script-based-on" class="nep-input" bind:value={basedOn} placeholder="result id or previous note" />
    </div>

    {#if saveError}
      <p class="rounded-lg border border-nep-red/50 bg-nep-red/10 px-3 py-2 text-sm text-nep-red" role="alert">
        {saveError}
      </p>
    {/if}
    {#if saveNotice}
      <p class="rounded-lg border border-nep-cyan/40 bg-nep-cyan/10 px-3 py-2 text-sm text-nep-cyan" role="status">
        {saveNotice}
      </p>
    {/if}

    <div class="flex justify-end">
      <button type="submit" class="nep-button nep-button-primary" disabled={saving}>
        {saving ? 'Saving…' : 'Save new version'}
      </button>
    </div>
  </form>
</div>
