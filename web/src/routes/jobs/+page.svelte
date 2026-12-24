<script lang="ts">
  import JobsView from '$lib/components/JobsView.svelte';
  import type { PageData } from './$types';

  export let data: PageData;
</script>

<svelte:head>
  <title>Jobs — Nepatrix Studio</title>
</svelte:head>

<JobsView jobs={data.jobs} stories={data.stories} />
