<script lang="ts">
  import {
    ApiError,
    acceptResult,
    createJob,
    getContextPack,
    getJob,
    importJobResult,
    rejectResult,
    reopenJob,
    setClaimVerified
  } from '../api';
  import { formatDateTime } from '../format';
  import { addToast } from '../toasts';
  import type { Job, JobDetail, JobState, Story } from '../types';
  import Modal from './Modal.svelte';
  import ScriptDiff from './ScriptDiff.svelte';

  export let jobs: Job[] = [];
  export let stories: Story[] = [];

  const JOB_TYPE_OPTIONS = [
    'script.draft',
    'script.adapt',
    'script.hooks',
    'story.research',
    'shotlist.make',
    'asr.transcribe',
    'asset.generate.image',
    'asset.generate.video',
    'radar.fetch',
    'radar.rank',
    'assembly.rough_cut',
    'export.platforms',
    'analytics.summarise'
  ];

  const STATE_TABS: Array<{ value: 'all' | JobState; label: string }> = [
    { value: 'all', label: 'All' },
    { value: 'open', label: 'Open' },
    { value: 'claimed', label: 'Claimed' },
    { value: 'done', label: 'Done' },
    { value: 'failed', label: 'Failed' }
  ];

  let localJobs: Job[] = jobs;
  $: localJobs = jobs;

  let stateFilter: 'all' | JobState = 'all';
  let typeFilter = 'all';
  let selectedId: string | null = null;
  let detail: JobDetail | null = null;
  let detailLoading = false;
  let actionError = '';
  let busy = false;
  let claimBusyId: string | null = null;

  // Context pack
  let contextPack = '';
  let contextPackOpen = false;
  let contextPackLoading = false;
  let confidentialPrompt = false;

  // Import result
  let importText = '';
  let importModel = '';
  let importNotes = '';

  // Review / edit / reject
  let editMode = false;
  let editedOutputText = '';
  let rejectReason = '';
  let rejectReopen = false;

  // Create job modal
  let showCreate = false;
  let newType = 'script.draft';
  let newStory = '';
  let newSchema = '';
  let newParamsText = '{}';
  let createError = '';

  $: availableTypes = Array.from(new Set(localJobs.map((j) => j.type))).sort();
  $: unverifiedClaimsCount =
    detail?.result?.claims?.filter((claim) => claim.status === 'unverified').length ?? 0;

  $: filteredJobs = localJobs.filter((job) => {
    if (stateFilter !== 'all' && job.status !== stateFilter) return false;
    if (typeFilter !== 'all' && job.type !== typeFilter) return false;
    return true;
  });

  function stateBadgeClass(state: JobState): string {
    switch (state) {
      case 'open':
        return 'border-nep-cyan/40 bg-nep-cyan/10 text-nep-cyan';
      case 'claimed':
        return 'border-nep-amber/40 bg-nep-amber/10 text-nep-amber';
      case 'done':
        return 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300';
      case 'failed':
        return 'border-nep-red/40 bg-nep-red/10 text-nep-red';
    }
  }

  function reviewBadgeClass(status: string): string {
    if (status === 'accepted') return 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300';
    return 'border-nep-red/40 bg-nep-red/10 text-nep-red';
  }

  function replaceJob(updated: Job) {
    const exists = localJobs.some((item) => item.id === updated.id);
    localJobs = exists
      ? localJobs.map((item) => (item.id === updated.id ? updated : item))
      : [updated, ...localJobs];
  }

  async function selectJob(jobId: string) {
    selectedId = jobId;
    detailLoading = true;
    actionError = '';
    contextPack = '';
    contextPackOpen = false;
    confidentialPrompt = false;
    editMode = false;
    rejectReason = '';
    try {
      detail = await getJob(jobId);
      if (detail.result) {
        editedOutputText = JSON.stringify(detail.result.output, null, 2);
      }
    } catch (error) {
      detail = null;
      actionError = error instanceof ApiError ? error.message : 'Failed to load job details.';
    } finally {
      detailLoading = false;
    }
  }

  async function handleCreateJob() {
    createError = '';
    let parsedParams: Record<string, unknown> = {};
    const trimmedParams = newParamsText.trim();
    if (trimmedParams) {
      try {
        const parsed = JSON.parse(trimmedParams);
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
          createError = 'Params must be a JSON object.';
          return;
        }
        parsedParams = parsed as Record<string, unknown>;
      } catch {
        createError = 'Params must be valid JSON.';
        return;
      }
    }
    busy = true;
    try {
      const created = await createJob({
        type: newType,
        story: newStory.trim() || null,
        output_schema: newSchema.trim() || null,
        params: parsedParams
      });
      replaceJob(created);
      showCreate = false;
      newStory = '';
      newSchema = '';
      newParamsText = '{}';
      addToast(`Created job ${created.id}`);
      await selectJob(created.id);
    } catch (error) {
      createError = error instanceof ApiError ? error.message : 'Could not create job.';
    } finally {
      busy = false;
    }
  }

  async function handleLoadContextPack(confirmConfidential = false) {
    if (!selectedId) return;
    contextPackLoading = true;
    actionError = '';
    if (!confirmConfidential) confidentialPrompt = false;
    try {
      contextPack = await getContextPack(selectedId, confirmConfidential);
      contextPackOpen = true;
      confidentialPrompt = false;
    } catch (error) {
      const detail =
        error instanceof ApiError && error.detail && typeof error.detail === 'object'
          ? (error.detail as { code?: string })
          : null;
      if (!confirmConfidential && detail?.code === 'confidential') {
        confidentialPrompt = true;
      } else {
        actionError = error instanceof ApiError ? error.message : 'Could not load context pack.';
      }
    } finally {
      contextPackLoading = false;
    }
  }

  async function handleCopyContextPack() {
    if (!contextPack) return;
    try {
      await navigator.clipboard?.writeText(contextPack);
      addToast('Context pack copied to clipboard');
    } catch {
      addToast('Copy failed — select and copy manually', 'error');
    }
  }

  async function handleImportResult() {
    if (!selectedId) return;
    actionError = '';
    if (!importModel.trim()) {
      actionError = 'Enter a model name before importing.';
      return;
    }
    if (!importText.trim()) {
      actionError = 'Paste the model response before importing.';
      return;
    }
    busy = true;
    try {
      const res = await importJobResult(selectedId, {
        text: importText,
        model: importModel.trim(),
        notes: importNotes.trim() || undefined
      });
      replaceJob(res.job);
      importText = '';
      importNotes = '';
      if (!res.schema_valid) {
        addToast('Imported result failed schema validation (rejected:schema)', 'error');
      } else {
        addToast(`Result imported for ${selectedId}`);
      }
      await selectJob(selectedId);
    } catch (error) {
      actionError = error instanceof ApiError ? error.message : 'Could not import result.';
    } finally {
      busy = false;
    }
  }

  async function handleAccept(withEdits: boolean) {
    if (!selectedId || !detail?.result) return;
    actionError = '';
    let editedOutput: unknown = undefined;
    if (withEdits) {
      try {
        editedOutput = JSON.parse(editedOutputText);
      } catch {
        actionError = 'Edited output must be valid JSON.';
        return;
      }
    }
    busy = true;
    try {
      const res = await acceptResult(selectedId, editedOutput);
      addToast(
        res.accepted_path
          ? `Accepted → ${res.accepted_path}`
          : `Accepted result for ${selectedId}`
      );
      editMode = false;
      await selectJob(selectedId);
    } catch (error) {
      actionError = error instanceof ApiError ? error.message : 'Could not accept result.';
    } finally {
      busy = false;
    }
  }

  async function handleReject() {
    if (!selectedId || !detail?.result) return;
    actionError = '';
    if (!rejectReason.trim()) {
      actionError = 'Provide a reason before rejecting.';
      return;
    }
    busy = true;
    try {
      const res = await rejectResult(selectedId, rejectReason.trim(), rejectReopen);
      if (res.job) replaceJob(res.job);
      addToast(rejectReopen ? 'Result rejected and job reopened' : 'Result rejected');
      rejectReason = '';
      await selectJob(selectedId);
    } catch (error) {
      actionError = error instanceof ApiError ? error.message : 'Could not reject result.';
    } finally {
      busy = false;
    }
  }

  async function handleToggleClaim(claimId: string, verified: boolean) {
    if (!selectedId || !detail) return;
    actionError = '';
    claimBusyId = claimId;
    try {
      const res = await setClaimVerified(selectedId, claimId, verified);
      detail = { ...detail, result: res.result };
      addToast(verified ? 'Claim marked checked' : 'Claim marked unverified');
    } catch (error) {
      actionError = error instanceof ApiError ? error.message : 'Could not update claim.';
    } finally {
      claimBusyId = null;
    }
  }

  async function handleReopen() {
    if (!selectedId) return;
    actionError = '';
    busy = true;
    try {
      const updated = await reopenJob(selectedId, 'reopened from UI');
      replaceJob(updated);
      addToast(`Job ${selectedId} reopened`);
      await selectJob(selectedId);
    } catch (error) {
      actionError = error instanceof ApiError ? error.message : 'Could not reopen job.';
    } finally {
      busy = false;
    }
  }
</script>

<div class="space-y-4">
  <div class="flex flex-wrap items-center justify-between gap-3">
    <div>
      <h1 class="text-2xl font-bold tracking-tight">Jobs</h1>
      <p class="text-sm text-nep-muted">
        Create jobs, export context packs for free chat models, import outputs, and review results.
      </p>
    </div>
    <button
      type="button"
      class="nep-button-primary"
      on:click={() => {
        createError = '';
        showCreate = true;
      }}
    >
      + New job
    </button>
  </div>

  <div class="flex flex-wrap items-center gap-2">
    <div class="flex flex-wrap gap-1" role="tablist" aria-label="Filter jobs by state">
      {#each STATE_TABS as tab}
        <button
          type="button"
          role="tab"
          aria-selected={stateFilter === tab.value}
          class="rounded-lg border px-3 py-1.5 text-xs font-semibold transition {stateFilter === tab.value
            ? 'border-nep-cyan/60 bg-nep-cyan/15 text-nep-cyan'
            : 'border-nep-line bg-nep-panel text-nep-muted hover:text-nep-text'}"
          on:click={() => (stateFilter = tab.value)}
        >
          {tab.label}
        </button>
      {/each}
    </div>

    <label class="ml-auto flex items-center gap-2 text-xs text-nep-muted">
      <span>Type</span>
      <select class="nep-input py-1 text-xs" bind:value={typeFilter} aria-label="Filter jobs by type">
        <option value="all">All types</option>
        {#each availableTypes as jobType}
          <option value={jobType}>{jobType}</option>
        {/each}
      </select>
    </label>
  </div>

  <div class="grid gap-4 lg:grid-cols-[minmax(0,22rem)_1fr]">
    <section class="nep-panel divide-y divide-nep-line overflow-hidden" aria-label="Jobs list">
      {#if filteredJobs.length === 0}
        <p class="p-4 text-sm text-nep-muted">No jobs match the current filter.</p>
      {:else}
        {#each filteredJobs as job (job.id)}
          <button
            type="button"
            class="w-full p-3 text-left transition hover:bg-nep-panel2 {selectedId === job.id
              ? 'bg-nep-panel2 ring-1 ring-inset ring-nep-cyan/40'
              : ''}"
            data-testid="job-row"
            on:click={() => selectJob(job.id)}
          >
            <div class="flex items-center justify-between gap-2">
              <span class="truncate text-sm font-semibold text-nep-text">{job.type}</span>
              <span class="rounded-full border px-2 py-0.5 text-[11px] font-semibold uppercase {stateBadgeClass(job.status)}">
                {job.status}
              </span>
            </div>
            <p class="mt-1 truncate font-mono text-[11px] text-nep-muted">{job.id}</p>
            <div class="mt-1.5 flex flex-wrap items-center gap-2 text-[11px] text-nep-muted">
              {#if job.story}
                <span>{job.story}</span>
              {/if}
              {#if job.claim?.runner}
                <span class="text-nep-amber">runner: {job.claim.runner}</span>
              {/if}
            </div>
          </button>
        {/each}
      {/if}
    </section>

    <section class="nep-panel p-4" aria-label="Job details">
      {#if actionError}
        <div class="mb-3 rounded-lg border border-nep-red/40 bg-nep-red/10 px-3 py-2 text-sm text-nep-red" role="alert">
          {actionError}
        </div>
      {/if}

      {#if !selectedId}
        <p class="text-sm text-nep-muted">Select a job to view its context pack, import a result, or review changes.</p>
      {:else if detailLoading}
        <p class="text-sm text-nep-muted">Loading job…</p>
      {:else if detail}
        {@const job = detail.job}
        {@const result = detail.result}

        <div class="space-y-5">
          <div class="flex flex-wrap items-start justify-between gap-3 border-b border-nep-line pb-3">
            <div class="min-w-0">
              <div class="flex flex-wrap items-center gap-2">
                <h2 class="text-lg font-bold">{job.type}</h2>
                <span class="rounded-full border px-2 py-0.5 text-[11px] font-semibold uppercase {stateBadgeClass(job.status)}">
                  {job.status}
                </span>
              </div>
              <p class="mt-0.5 break-all font-mono text-xs text-nep-muted">{job.id}</p>
              <p class="mt-1 text-xs text-nep-muted">
                Created {formatDateTime(job.created_at)}
                {#if job.story}
                  · <a class="text-nep-cyan hover:underline" href="/stories/{job.story.replace(/^stories\//, '')}">{job.story}</a>
                {/if}
                · Schema: <span class="font-mono">{job.output_schema}</span>
              </p>
              {#if job.error}
                <p class="mt-2 text-xs text-nep-red">Error: {job.error}</p>
              {/if}
            </div>
            <div class="flex flex-wrap gap-2">
              <button
                type="button"
                class="nep-button text-xs"
                disabled={contextPackLoading}
                on:click={() => handleLoadContextPack(false)}
              >
                {contextPackLoading ? 'Loading…' : 'Export context pack'}
              </button>
              {#if job.status !== 'open'}
                <button
                  type="button"
                  class="nep-button text-xs"
                  disabled={busy}
                  on:click={handleReopen}
                >
                  Reopen
                </button>
              {/if}
            </div>
          </div>

          {#if confidentialPrompt}
            <div
              class="space-y-2 rounded-lg border border-nep-amber/50 bg-nep-amber/10 p-3 text-xs text-nep-amber"
              role="alert"
              data-testid="confidential-confirm"
            >
              <p>
                This story is marked <strong>confidential</strong>. Confirm before exporting its
                content into an external chat model.
              </p>
              <button
                type="button"
                class="nep-button border-nep-amber/50 text-xs text-nep-amber"
                disabled={contextPackLoading}
                on:click={() => handleLoadContextPack(true)}
              >
                Confirm and export
              </button>
            </div>
          {/if}

          {#if contextPackOpen}
            <div class="space-y-2 rounded-lg border border-nep-line bg-nep-bg/70 p-3">
              <div class="flex items-center justify-between">
                <h3 class="text-xs font-bold uppercase tracking-wider text-nep-muted">Context pack</h3>
                <button type="button" class="nep-button px-2 py-1 text-xs" on:click={handleCopyContextPack}>
                  Copy
                </button>
              </div>
              <pre class="max-h-64 overflow-auto whitespace-pre-wrap font-mono text-xs text-nep-text" data-testid="context-pack">{contextPack}</pre>
            </div>
          {/if}

          {#if result}
            <div class="space-y-3" data-testid="result-review">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <h3 class="text-sm font-bold">Result review</h3>
                {#if result.review}
                  <span
                    class="rounded-full border px-2 py-0.5 text-[11px] font-semibold uppercase {reviewBadgeClass(result.review.status)}"
                    data-testid="review-status"
                  >
                    {result.review.status}
                  </span>
                {:else}
                  <span class="rounded-full border border-nep-amber/40 bg-nep-amber/10 px-2 py-0.5 text-[11px] font-semibold uppercase text-nep-amber">
                    awaiting review
                  </span>
                {/if}
              </div>

              <p class="text-xs text-nep-muted">
                Runner: <span class="font-mono text-nep-text">{result.runner}</span> ·
                Model: <span class="font-mono text-nep-text">{result.model}</span> ·
                Cost: ₨ {result.cost.npr}
              </p>

              {#if result.review?.errors?.length}
                <div class="rounded-lg border border-nep-red/40 bg-nep-red/10 p-3 text-xs text-nep-red">
                  <p class="font-semibold">Schema validation errors:</p>
                  <ul class="mt-1 list-disc space-y-0.5 pl-4">
                    {#each result.review.errors as err}
                      <li>{err}</li>
                    {/each}
                  </ul>
                </div>
              {/if}

              {#if result.review?.accepted_path}
                <p class="text-xs text-emerald-300">
                  Saved to <span class="font-mono">{result.review.accepted_path}</span>
                </p>
              {/if}

              {#if detail.diff}
                <ScriptDiff diff={detail.diff} />
              {/if}

              {#if result.claims?.length}
                <div class="space-y-2 rounded-lg border border-nep-line bg-nep-bg/50 p-3" data-testid="claims-panel">
                  <div class="flex flex-wrap items-center justify-between gap-2">
                    <h4 class="text-xs font-bold uppercase tracking-wider text-nep-muted">
                      Factual claims
                    </h4>
                    <span
                      class="rounded-full border px-2 py-0.5 text-[11px] font-semibold {unverifiedClaimsCount > 0
                        ? 'border-nep-amber/40 bg-nep-amber/10 text-nep-amber'
                        : 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'}"
                      data-testid="claims-summary"
                    >
                      {unverifiedClaimsCount > 0 ? `${unverifiedClaimsCount} unverified` : 'all checked'}
                    </span>
                  </div>
                  <ul class="space-y-2">
                    {#each result.claims as claim (claim.id)}
                      <li
                        class="flex flex-wrap items-start justify-between gap-2 rounded-lg border px-2.5 py-2 text-xs {claim.status === 'unverified'
                          ? 'border-nep-amber/40 bg-nep-amber/5'
                          : 'border-emerald-500/30 bg-emerald-500/5'}"
                        data-testid="claim-row"
                      >
                        <div class="min-w-0 flex-1 space-y-1">
                          <p class="text-nep-text">{claim.text}</p>
                          <span
                            class="inline-block rounded-full border px-1.5 py-0.5 text-[10px] font-semibold uppercase {claim.status === 'unverified'
                              ? 'border-nep-amber/40 text-nep-amber'
                              : 'border-emerald-500/40 text-emerald-300'}"
                          >
                            {claim.status}
                          </span>
                          {#if claim.verified_at}
                            <span class="ml-1 text-[10px] text-nep-muted">checked {formatDateTime(claim.verified_at)}</span>
                          {/if}
                        </div>
                        <button
                          type="button"
                          class="nep-button px-2 py-1 text-[11px]"
                          disabled={claimBusyId === claim.id}
                          on:click={() => handleToggleClaim(claim.id, claim.status !== 'verified')}
                        >
                          {claimBusyId === claim.id
                            ? 'Saving…'
                            : claim.status === 'verified'
                              ? 'Mark unverified'
                              : 'Mark checked'}
                        </button>
                      </li>
                    {/each}
                  </ul>
                </div>
              {/if}

              {#if result.review?.status !== 'accepted'}
                <div class="space-y-3 rounded-lg border border-nep-line bg-nep-panel2/40 p-3">
                  {#if editMode}
                    <label class="block text-xs font-semibold text-nep-muted" for="edited-output">
                      Edit JSON output before accepting
                    </label>
                    <textarea
                      id="edited-output"
                      class="nep-input h-48 w-full font-mono text-xs"
                      bind:value={editedOutputText}
                    ></textarea>
                    <div class="flex flex-wrap gap-2">
                      <button type="button" class="nep-button-primary text-xs" disabled={busy} on:click={() => handleAccept(true)}>
                        Save & Accept
                      </button>
                      <button type="button" class="nep-button text-xs" on:click={() => (editMode = false)}>
                        Cancel edit
                      </button>
                    </div>
                  {:else}
                    <div class="flex flex-wrap gap-2">
                      <button type="button" class="nep-button-primary text-xs" disabled={busy} on:click={() => handleAccept(false)}>
                        Accept
                      </button>
                      <button type="button" class="nep-button text-xs" disabled={busy} on:click={() => (editMode = true)}>
                        Edit then accept
                      </button>
                    </div>
                  {/if}

                  <div class="flex flex-wrap items-center gap-2 border-t border-nep-line pt-3">
                    <input
                      type="text"
                      class="nep-input flex-1 text-xs"
                      placeholder="Rejection reason…"
                      aria-label="Rejection reason"
                      bind:value={rejectReason}
                    />
                    <label class="flex items-center gap-1.5 text-xs text-nep-muted">
                      <input type="checkbox" bind:checked={rejectReopen} />
                      Reopen job
                    </label>
                    <button
                      type="button"
                      class="nep-button border-nep-red/50 text-xs text-nep-red hover:bg-nep-red/10"
                      disabled={busy}
                      on:click={handleReject}
                    >
                      Reject
                    </button>
                  </div>
                </div>
              {/if}
            </div>
          {/if}

          {#if job.status === 'open' || job.status === 'claimed'}
            <form class="space-y-3 border-t border-nep-line pt-4" on:submit|preventDefault={handleImportResult}>
              <h3 class="text-sm font-bold">Import chat result</h3>
              <div class="grid gap-3 sm:grid-cols-2">
                <label class="block text-xs text-nep-muted">
                  Model name
                  <input
                    type="text"
                    class="nep-input mt-1 w-full text-xs"
                    placeholder="e.g. gemini-chat"
                    bind:value={importModel}
                  />
                </label>
                <label class="block text-xs text-nep-muted">
                  Notes (optional)
                  <input
                    type="text"
                    class="nep-input mt-1 w-full text-xs"
                    placeholder="Any caveats or doubts"
                    bind:value={importNotes}
                  />
                </label>
              </div>
              <label class="block text-xs text-nep-muted">
                Pasted model response (raw JSON or markdown block)
                <textarea
                  class="nep-input mt-1 h-32 w-full font-mono text-xs"
                  placeholder="Paste the response from your chat model…"
                  bind:value={importText}
                ></textarea>
              </label>
              <button type="submit" class="nep-button-primary text-xs" disabled={busy}>
                Import result
              </button>
            </form>
          {/if}
        </div>
      {/if}
    </section>
  </div>
</div>

{#if showCreate}
  <Modal title="New job" on:close={() => (showCreate = false)}>
    <form class="space-y-3" on:submit|preventDefault={handleCreateJob}>
      {#if createError}
        <p class="rounded-lg border border-nep-red/40 bg-nep-red/10 px-3 py-2 text-xs text-nep-red" role="alert">
          {createError}
        </p>
      {/if}
      <label class="block text-xs text-nep-muted">
        Job type
        <select class="nep-input mt-1 w-full text-sm" bind:value={newType}>
          {#each JOB_TYPE_OPTIONS as option}
            <option value={option}>{option}</option>
          {/each}
        </select>
      </label>
      <label class="block text-xs text-nep-muted">
        Story (optional)
        <select class="nep-input mt-1 w-full text-sm" bind:value={newStory}>
          <option value="">None</option>
          {#each stories as story}
            <option value={story.slug}>{story.title} ({story.slug})</option>
          {/each}
        </select>
      </label>
      <label class="block text-xs text-nep-muted">
        Output schema override (optional)
        <input
          type="text"
          class="nep-input mt-1 w-full font-mono text-xs"
          placeholder="schemas/script.v1.json"
          bind:value={newSchema}
        />
      </label>
      <label class="block text-xs text-nep-muted">
        Params (JSON object)
        <textarea class="nep-input mt-1 h-24 w-full font-mono text-xs" bind:value={newParamsText}></textarea>
      </label>
      <div class="flex justify-end gap-2 pt-2">
        <button type="button" class="nep-button text-xs" on:click={() => (showCreate = false)}>
          Cancel
        </button>
        <button type="submit" class="nep-button-primary text-xs" disabled={busy}>
          Create job
        </button>
      </div>
    </form>
  </Modal>
{/if}
