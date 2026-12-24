<script lang="ts">
  import '../app.css';
  import { onDestroy, onMount } from 'svelte';
  import { invalidateAll } from '$app/navigation';
  import { SSE_EVENT_TYPES, describeEvent } from '$lib/events';
  import { addToast, removeToast, toasts } from '$lib/toasts';

  let connected = false;
  let eventSource: EventSource | null = null;

  onMount(() => {
    if (typeof EventSource === 'undefined') return;
    eventSource = new EventSource('/api/events');
    const onEvent = (event: Event) => {
      const messageEvent = event as MessageEvent<string>;
      let payload: Record<string, unknown> = {};
      try {
        const parsed = JSON.parse(messageEvent.data);
        payload = (parsed && typeof parsed === 'object' ? parsed.data : {}) ?? {};
      } catch {
        payload = {};
      }
      connected = true;
      const message = describeEvent(messageEvent.type, payload);
      if (message) {
        addToast(message, messageEvent.type === 'sync.failed' ? 'error' : 'info');
      }
      if (messageEvent.type !== 'connected') {
        invalidateAll();
      }
    };
    for (const type of SSE_EVENT_TYPES) {
      eventSource.addEventListener(type, onEvent);
    }
    eventSource.onopen = () => {
      connected = true;
    };
    eventSource.onerror = () => {
      connected = false;
    };
  });

  onDestroy(() => {
    eventSource?.close();
  });
</script>

<svelte:head>
  <title>Nepatrix Studio</title>
</svelte:head>

<div class="min-h-screen">
  <header class="sticky top-0 z-30 border-b border-nep-line bg-nep-bg/90 backdrop-blur">
    <div class="mx-auto flex max-w-[1600px] flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
      <a href="/board" class="flex items-center gap-2 text-sm font-bold tracking-[0.2em] text-nep-text">
        <span class="h-2 w-2 rounded-full bg-nep-cyan shadow-[0_0_10px_#00E5FF]"></span>
        NEPATRIX STUDIO
      </a>
      <nav class="flex items-center gap-1 text-sm" aria-label="Main navigation">
        <a
          class="rounded-lg px-2.5 py-1.5 font-semibold text-nep-muted hover:bg-nep-panel2 hover:text-nep-text"
          href="/board"
        >
          Board
        </a>
        <a
          class="rounded-lg px-2.5 py-1.5 font-semibold text-nep-muted hover:bg-nep-panel2 hover:text-nep-text"
          href="/jobs"
        >
          Jobs
        </a>
      </nav>
      <div class="ml-auto flex items-center gap-3 text-xs text-nep-muted">
        <span
          class="inline-flex items-center gap-1.5"
          title={connected ? 'Live updates connected' : 'Reconnecting to live updates'}
        >
          <span
            class="h-2 w-2 rounded-full {connected ? 'animate-pulse bg-nep-cyan' : 'bg-nep-red'}"
          ></span>
          {connected ? 'Live' : 'Offline'}
        </span>
      </div>
    </div>
  </header>

  <main class="mx-auto max-w-[1600px] px-4 py-5">
    <slot />
  </main>
</div>

<div
  class="fixed bottom-4 right-4 z-50 flex w-[min(24rem,calc(100vw-2rem))] flex-col gap-2"
  aria-live="polite"
>
  {#each $toasts as toast (toast.id)}
    <div
      class="flex items-start justify-between gap-3 rounded-lg border px-3 py-2 text-sm shadow-xl {toast.kind ===
      'error'
        ? 'border-nep-red/50 bg-[#2a1118] text-nep-red'
        : 'border-nep-cyan/40 bg-[#0b1a24] text-nep-text'}"
    >
      <span>{toast.message}</span>
      <button
        type="button"
        aria-label="Dismiss notification"
        class="text-xs opacity-70 hover:opacity-100"
        on:click={() => removeToast(toast.id)}
      >
        ✕
      </button>
    </div>
  {/each}
</div>
