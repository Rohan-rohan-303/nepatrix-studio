<script lang="ts">
  import { createEventDispatcher } from 'svelte';

  export let title = '';
  export let wide = false;

  const dispatch = createEventDispatcher<{ close: void }>();

  function handleKeydown(event: KeyboardEvent) {
    if (event.key === 'Escape') dispatch('close');
  }
</script>

<svelte:window on:keydown={handleKeydown} />

<!-- svelte-ignore a11y-click-events-have-key-events a11y-no-static-element-interactions -->
<div
  class="fixed inset-0 z-40 flex items-start justify-center overflow-y-auto bg-black/70 p-4 pt-[8vh]"
  role="presentation"
  on:click|self={() => dispatch('close')}
>
  <div
    class="nep-panel w-full {wide ? 'max-w-3xl' : 'max-w-lg'} p-5 shadow-2xl"
    role="dialog"
    aria-modal="true"
    aria-label={title}
  >
    <div class="mb-4 flex items-center justify-between gap-4">
      <h2 class="text-lg font-bold">{title}</h2>
      <button
        type="button"
        class="nep-button px-2 py-1 text-xs"
        aria-label="Close dialog"
        on:click={() => dispatch('close')}
      >
        ✕
      </button>
    </div>
    <slot />
  </div>
</div>
