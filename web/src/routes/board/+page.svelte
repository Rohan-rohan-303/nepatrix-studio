<script lang="ts">
  import { invalidateAll } from '$app/navigation';
  import BoardView from '$lib/components/BoardView.svelte';
  import type { PageData } from './$types';

  export let data: PageData;
</script>

<BoardView stories={data.stories} reload={invalidateAll} />
