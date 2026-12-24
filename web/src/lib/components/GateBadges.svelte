<script lang="ts">
  import { GATE_BADGES, gateActive } from '../board';
  import type { Story } from '../types';

  export let story: Story;
  export let compact = false;
</script>

<div class="flex flex-wrap gap-1" aria-label="Gate status">
  {#each GATE_BADGES as badge}
    {@const active = gateActive(story, badge.key)}
    <span
      class="nep-chip {active
        ? 'border-nep-cyan/50 bg-nep-cyan/10 text-nep-cyan'
        : 'text-nep-muted'}"
      title={`${badge.label}: ${active ? 'approved' : 'not approved'}`}
    >
      <span aria-hidden="true">{active ? '✓' : '○'}</span>
      {#if !compact}{badge.label}{/if}
    </span>
  {/each}
</div>
