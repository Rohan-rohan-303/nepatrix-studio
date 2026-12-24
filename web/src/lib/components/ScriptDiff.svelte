<script lang="ts">
  import type { ScriptDiff } from '../types';

  export let diff: ScriptDiff | null = null;
  export let loading = false;
  export let error = '';
</script>

<div class="rounded-lg border border-nep-line bg-nep-bg/70" aria-label="Script diff" data-testid="script-diff">
  {#if loading}
    <p class="p-3 text-sm text-nep-muted">Loading diff…</p>
  {:else if error}
    <p class="p-3 text-sm text-nep-red" role="alert">{error}</p>
  {:else if !diff}
    <p class="p-3 text-sm text-nep-muted">Choose two versions and click Compare to see changes.</p>
  {:else if diff.lines.length === 0}
    <p class="p-3 text-sm text-nep-muted">No differences between {diff.a} and {diff.b}.</p>
  {:else}
    <div class="flex items-center justify-between border-b border-nep-line px-3 py-2 text-xs text-nep-muted">
      <span class="font-semibold text-nep-text">{diff.a} → {diff.b}</span>
      <span>{diff.lines.filter((line) => line.kind === 'add').length} added · {diff.lines.filter((line) => line.kind === 'remove').length} removed</span>
    </div>
    <div class="max-h-80 overflow-auto p-2 font-mono text-xs leading-relaxed" role="log" aria-label="Diff lines">
      {#each diff.lines as line}
        <div
          class="whitespace-pre-wrap rounded px-2 py-0.5 {line.kind === 'add'
            ? 'bg-emerald-500/10 text-emerald-300'
            : line.kind === 'remove'
              ? 'bg-rose-500/10 text-rose-300'
              : line.kind === 'meta'
                ? 'text-nep-purple'
                : 'text-nep-muted'}"
          data-kind={line.kind}
          data-testid="diff-line"
        >
          <span aria-hidden="true" class="mr-2 inline-block w-3 select-none">{line.kind === 'add' ? '+' : line.kind === 'remove' ? '-' : line.kind === 'meta' ? '@' : ' '}</span>{line.text}
        </div>
      {/each}
    </div>
  {/if}
</div>
