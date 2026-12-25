<script lang="ts">
  import { onMount } from 'svelte';
  import {
    ApiError,
    assemblyExportUrl,
    assemblyPreviewUrl,
    buildAssembly,
    getAssembly,
    saveAssemblyTranscript
  } from '../api';
  import type {
    AssemblyBuildPayload,
    AssemblyBuildResponse,
    AssemblyMissingShot,
    AssemblyOutputsFlags,
    AssemblyState,
    EditPlan,
    EditPlanClip,
    ShotlistDoc,
    TranscriptDoc
  } from '../types';

  export let slug: string;

  let loading = true;
  let busy = false;
  let error = '';
  let notice = '';
  let state: AssemblyState | null = null;
  let transcript: TranscriptDoc | null = null;
  let transcriptJson = '';
  let shotlistText = '';
  let narrationPath = '';
  let fps = 30;
  let plan: EditPlan | null = null;
  let missingShots: AssemblyMissingShot[] = [];
  let outputsFlags: AssemblyOutputsFlags = {
    edit_plan: false,
    edl: false,
    srt: false,
    missing_shots: false,
    preview: false
  };
  let previewAvailable = false;
  let previewToken = '';
  let result: AssemblyBuildResponse | null = null;

  $: fpsOptions = state?.fps_options?.length ? state.fps_options : [24, 25, 30, 50, 60];
  $: hasEdl = outputsFlags.edl;
  $: hasSrt = outputsFlags.srt;
  $: previewSummary = result
    ? result.outputs.preview_status === 'rendered' ||
      result.outputs.preview_status === 'rendered:silent'
      ? `${result.outputs.preview_frames ?? '?'} / ${result.outputs.preview_expected_frames ?? '?'} decoded frames · ${
          result.outputs.preview_audio
            ? result.outputs.preview_audio_verified
              ? 'narration audio verified'
              : 'audio not verified'
            : 'silent preview'
        }`
      : `Preview ${result.outputs.preview_status}${result.outputs.preview_error ? `: ${result.outputs.preview_error}` : ''}`
    : previewAvailable
      ? 'Preview ready'
      : 'No preview built yet';

  onMount(() => {
    void loadState();
  });

  function errorMessage(value: unknown, fallback: string): string {
    if (value instanceof ApiError) return value.message;
    return value instanceof Error && value.message ? value.message : fallback;
  }

  function cloneTranscript(doc: TranscriptDoc): TranscriptDoc {
    return {
      ...(doc.language ? { language: doc.language } : {}),
      segments: (doc.segments ?? []).map((segment) => ({ ...segment }))
    };
  }

  async function loadState() {
    loading = true;
    error = '';
    try {
      const data = await getAssembly(slug);
      state = data;
      transcript = data.transcript ? cloneTranscript(data.transcript) : null;
      transcriptJson = data.transcript ? JSON.stringify(data.transcript, null, 2) : '';
      shotlistText = JSON.stringify(data.shotlist ?? { shots: [] }, null, 2);
      plan = data.edit_plan;
      missingShots = data.missing_shots ?? [];
      outputsFlags = data.outputs;
      previewAvailable = data.preview_available;
      previewToken = data.edit_plan_version ?? '';
      result = null;
      if (data.edit_plan) fps = data.edit_plan.fps;
    } catch (err) {
      error = errorMessage(err, 'Could not load assembly state.');
    } finally {
      loading = false;
    }
  }

  function parseJsonObject(raw: string, label: string): Record<string, unknown> {
    let parsed: unknown;
    try {
      parsed = JSON.parse(raw);
    } catch {
      throw new Error(`${label} must be valid JSON.`);
    }
    if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) {
      throw new Error(`${label} must be a JSON object.`);
    }
    return parsed as Record<string, unknown>;
  }

  function parseTranscriptInput(): TranscriptDoc {
    if (transcript) return cloneTranscript(transcript);
    const parsed = parseJsonObject(transcriptJson, 'Transcript JSON');
    if (!Array.isArray(parsed.segments)) {
      throw new Error('Transcript JSON needs a segments array.');
    }
    return parsed as unknown as TranscriptDoc;
  }

  function parseShotlistInput(): ShotlistDoc {
    const parsed = parseJsonObject(shotlistText, 'Shot list JSON');
    if (!Array.isArray(parsed.shots)) {
      throw new Error('Shot list JSON needs a shots array.');
    }
    return parsed as unknown as ShotlistDoc;
  }

  function applyTranscriptJson() {
    error = '';
    notice = '';
    try {
      transcript = parseTranscriptInput();
      transcriptJson = JSON.stringify(transcript, null, 2);
      notice = `Loaded ${transcript.segments.length} transcript segment(s) for editing.`;
    } catch (err) {
      error = errorMessage(err, 'Could not parse transcript JSON.');
    }
  }

  async function handleSaveTranscript() {
    if (busy) return;
    error = '';
    notice = '';
    busy = true;
    try {
      const current = parseTranscriptInput();
      const saved = await saveAssemblyTranscript(slug, current);
      transcript = cloneTranscript(saved.transcript);
      transcriptJson = JSON.stringify(saved.transcript, null, 2);
      notice = `Saved transcript ${saved.version}.`;
    } catch (err) {
      error = errorMessage(err, 'Could not save transcript version.');
    } finally {
      busy = false;
    }
  }

  async function handleBuild() {
    if (busy) return;
    error = '';
    notice = '';
    busy = true;
    try {
      const shotlist = parseShotlistInput();
      const payload: AssemblyBuildPayload = {
        fps: Number(fps),
        narration_path: narrationPath.trim() || null,
        shotlist,
        render_preview: true,
        preview_width: 640,
        preview_height: 360
      };
      if (transcript) {
        payload.transcript = cloneTranscript(transcript);
      } else if (transcriptJson.trim()) {
        payload.transcript = parseTranscriptInput();
      }
      const response = await buildAssembly(slug, payload);
      result = response;
      plan = response.edit_plan;
      missingShots = response.missing_shots ?? [];
      previewAvailable = response.preview_available;
      previewToken = response.version;
      outputsFlags = {
        edit_plan: true,
        edl: true,
        srt: true,
        missing_shots: true,
        preview: response.preview_available
      };
      fps = response.edit_plan.fps;
      notice =
        response.outputs.preview_status === 'rendered' ||
        response.outputs.preview_status === 'rendered:silent'
          ? `Built ${response.version} with verified preview.`
          : `Built ${response.version}: ${response.outputs.preview_status}.`;
    } catch (err) {
      error = errorMessage(err, 'Could not build assembly.');
    } finally {
      busy = false;
    }
  }

  function clipClass(clip: EditPlanClip): string {
    if (clip.status === 'missing') return 'border-red-500/50 bg-red-500/10 text-red-200';
    switch (clip.kind) {
      case 'ai':
        return 'border-purple-500/50 bg-purple-500/10 text-purple-200';
      case 'stock':
        return 'border-cyan-500/50 bg-cyan-500/10 text-cyan-200';
      case 'library':
        return 'border-amber-500/50 bg-amber-500/10 text-amber-200';
      default:
        return 'border-emerald-500/50 bg-emerald-500/10 text-emerald-200';
    }
  }

  function clipTypeLabel(clip: EditPlanClip): string {
    if (clip.status === 'missing') return clip.source ? 'missing' : 'no shot';
    return clip.kind ?? 'own';
  }
</script>

<div class="space-y-4" data-testid="assembly-panel">
  {#if loading}
    <p class="text-sm text-nep-muted">Loading assembly…</p>
  {:else}
    {#if error}
      <div class="rounded-lg border border-red-500/40 bg-red-500/10 p-3 text-sm text-red-200" role="alert">
        {error}
      </div>
    {/if}
    {#if notice}
      <div class="rounded-lg border border-nep-cyan/40 bg-nep-cyan/10 p-3 text-sm text-nep-cyan" role="status">
        {notice}
      </div>
    {/if}

    <div class="flex flex-wrap items-center justify-between gap-2">
      <div>
        <h2 class="text-lg font-bold">Rough-cut Assembly</h2>
        <p class="text-xs text-nep-muted">
          {#if state?.transcript_version}Transcript {state.transcript_version} · {/if}
          {#if state?.shotlist_version}Shot list {state.shotlist_version} · {/if}
          {#if state?.edit_plan_version}Edit plan {state.edit_plan_version}{:else}No edit plan yet{/if}
        </p>
      </div>
      <button
        type="button"
        class="nep-button-primary"
        disabled={busy}
        data-testid="build-assembly"
        on:click={handleBuild}
      >
        {busy ? 'Building…' : 'Build preview'}
      </button>
    </div>

    <div class="grid gap-4 lg:grid-cols-2">
      <section class="space-y-3 rounded-lg border border-nep-line bg-nep-panel/60 p-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h3 class="text-xs font-bold uppercase tracking-wider text-nep-muted">Transcript editor</h3>
          <button
            type="button"
            class="nep-button px-2.5 py-1 text-xs"
            disabled={busy || (!transcript && !transcriptJson.trim())}
            data-testid="save-transcript"
            on:click={handleSaveTranscript}
          >
            Save transcript version
          </button>
        </div>

        {#if transcript}
          <p class="text-[11px] text-nep-muted">
            Correct Nepali segment text; edits mark the segment <code>corrected</code>.
          </p>
          <div class="space-y-2">
            {#each transcript.segments as segment, index (index)}
              <div class="rounded-lg border border-nep-line bg-nep-bg/50 p-2.5" data-testid="transcript-segment">
                <div class="mb-1 flex flex-wrap items-center justify-between gap-2 text-[11px] text-nep-muted">
                  <span>
                    {segment.id ?? `seg_${String(index + 1).padStart(3, '0')}`} ·
                    {Number(segment.start).toFixed(2)}s → {Number(segment.end).toFixed(2)}s
                  </span>
                  {#if segment.corrected}
                    <span class="nep-chip border-nep-cyan/40 text-nep-cyan">corrected</span>
                  {/if}
                </div>
                <textarea
                  class="nep-input min-h-[3rem] w-full text-sm"
                  rows="2"
                  aria-label={`Segment ${segment.id ?? index + 1} text`}
                  data-testid={`segment-text-${index}`}
                  bind:value={segment.text}
                  on:input={() => (segment.corrected = true)}
                ></textarea>
              </div>
            {/each}
          </div>
        {:else}
          <p class="text-[11px] text-nep-muted">
            No saved transcript found. Paste a <code>transcript.v1</code> JSON document and apply it.
          </p>
          <textarea
            class="nep-input min-h-[8rem] w-full font-mono text-xs"
            aria-label="Transcript JSON"
            data-testid="transcript-json"
            bind:value={transcriptJson}
          ></textarea>
          <button
            type="button"
            class="nep-button px-2.5 py-1 text-xs"
            data-testid="apply-transcript-json"
            on:click={applyTranscriptJson}
          >
            Use transcript JSON
          </button>
        {/if}
      </section>

      <section class="space-y-3 rounded-lg border border-nep-line bg-nep-panel/60 p-3">
        <h3 class="text-xs font-bold uppercase tracking-wider text-nep-muted">Shot list, narration & timebase</h3>
        <div class="grid gap-2 sm:grid-cols-2">
          <label class="space-y-1 text-xs">
            <span class="text-nep-muted">Narration WAV (media-relative)</span>
            <input
              class="nep-input w-full"
              placeholder="audio/narration.wav"
              aria-label="Narration path"
              data-testid="narration-path"
              bind:value={narrationPath}
            />
          </label>
          <label class="space-y-1 text-xs">
            <span class="text-nep-muted">Timeline FPS</span>
            <select
              class="nep-input w-full"
              aria-label="Timeline FPS"
              data-testid="assembly-fps"
              value={fps}
              on:change={(event) => (fps = Number(event.currentTarget.value))}
            >
              {#each fpsOptions as option (option)}
                <option value={option}>{option} fps</option>
              {/each}
            </select>
          </label>
        </div>
        <label class="block space-y-1 text-xs">
          <span class="text-nep-muted">Shot list JSON (<code>shotlist.v1</code>)</span>
          <textarea
            class="nep-input min-h-[9rem] w-full font-mono text-xs"
            aria-label="Shot list JSON"
            data-testid="shotlist-json"
            bind:value={shotlistText}
          ></textarea>
        </label>
      </section>
    </div>

    <section class="space-y-3 rounded-lg border border-nep-line bg-nep-panel/60 p-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 class="text-xs font-bold uppercase tracking-wider text-nep-muted">Preview & exports</h3>
          <p class="text-[11px] text-nep-muted" data-testid="assembly-preview-status">{previewSummary}</p>
        </div>
        <div class="flex flex-wrap gap-2">
          {#if hasEdl}
            <a
              class="nep-button px-2.5 py-1 text-xs"
              href={assemblyExportUrl(slug, 'edl')}
              download
              data-testid="export-edl"
            >Export EDL</a>
          {/if}
          {#if hasSrt}
            <a
              class="nep-button px-2.5 py-1 text-xs"
              href={assemblyExportUrl(slug, 'srt')}
              download
              data-testid="export-srt"
            >Export SRT</a>
          {/if}
          <button
            type="button"
            class="nep-button px-2.5 py-1 text-xs opacity-50"
            disabled
            title="FCPXML export is deferred per design §14.3 ('later')"
            data-testid="export-fcpxml"
          >Export FCPXML (later)</button>
        </div>
      </div>

      {#if previewAvailable}
        <!-- svelte-ignore a11y-media-has-caption -->
        <video
          class="max-h-[360px] w-full rounded-lg border border-nep-line bg-black"
          controls
          preload="metadata"
          data-testid="assembly-preview"
          src={assemblyPreviewUrl(slug, previewToken)}
        ></video>
      {:else}
        <div class="rounded-lg border border-dashed border-nep-line p-4 text-center text-xs text-nep-muted">
          No preview video yet. Set a narration path if available, then click <strong>Build preview</strong>.
        </div>
      {/if}
    </section>

    {#if plan}
      <section class="space-y-2 rounded-lg border border-nep-line bg-nep-panel/60 p-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h3 class="text-xs font-bold uppercase tracking-wider text-nep-muted">Transcript-aligned timeline</h3>
          <p class="text-[11px] text-nep-muted">
            {plan.fps} fps · {plan.total_frames} frames · {Number(plan.duration_seconds).toFixed(2)}s · out exclusive
          </p>
        </div>
        <div class="flex gap-1.5 overflow-x-auto pb-1" data-testid="assembly-timeline">
          {#each plan.clips as clip (clip.id)}
            <div
              class="min-w-[8rem] rounded-lg border p-2 text-[11px] {clipClass(clip)}"
              style={`flex: ${Math.max(clip.duration_frames, 1)} 1 0%`}
              data-testid="timeline-clip"
              data-status={clip.status}
              data-kind={clip.kind ?? ''}
            >
              <div class="flex items-center justify-between gap-2 font-semibold">
                <span>{clip.id}</span>
                <span class="uppercase">{clipTypeLabel(clip)}</span>
              </div>
              <div class="mt-1 opacity-80">
                rec {clip.rec_in}→{clip.rec_out} · {clip.duration_frames}f
              </div>
              <div class="mt-1 truncate" title={clip.description || clip.source || 'Missing media'}>
                {clip.description || clip.source || 'Missing media'}
              </div>
              <div class="mt-1 truncate opacity-75" title={clip.source ?? 'No source'}>
                {clip.source ?? 'no source'}
              </div>
            </div>
          {/each}
        </div>
        {#if missingShots.length}
          <div class="rounded-lg border border-red-500/40 bg-red-500/10 p-2.5">
            <h4 class="text-xs font-bold uppercase tracking-wider text-red-200">
              Missing shots ({missingShots.length})
            </h4>
            <ul class="mt-1 space-y-1 text-[11px] text-red-100" data-testid="missing-shots">
              {#each missingShots as shot, index (index)}
                <li class="flex flex-wrap gap-x-2">
                  <span class="font-mono">{shot.segment_id ?? 'unassigned'}</span>
                  <span>{shot.rec_in}→{shot.rec_out}f</span>
                  <span>{shot.reason}</span>
                  {#if shot.text}<span class="opacity-80">“{shot.text}”</span>{/if}
                </li>
              {/each}
            </ul>
          </div>
        {:else}
          <p class="text-[11px] text-emerald-300" data-testid="missing-shots-empty">All transcript segments have media assigned.</p>
        {/if}
      </section>
    {:else}
      <div class="rounded-lg border border-dashed border-nep-line p-4 text-center text-xs text-nep-muted">
        No edit plan built yet. Build a preview to align shots to transcript segments.
      </div>
    {/if}
  {/if}
</div>
