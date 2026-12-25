import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, waitFor } from '@testing-library/svelte';
import AssemblyPanel from './AssemblyPanel.svelte';
import type { AssemblyState, EditPlan } from '../types';
import { bodyOf, jsonResponse, mockFetch } from '../../test/helpers';

afterEach(() => {
  vi.unstubAllGlobals();
});

function makeState(): AssemblyState {
  return {
    slug: 'momo-ad',
    transcript_version: 'v1',
    transcript: {
      language: 'ne',
      segments: [
        { id: 's1', start: 0, end: 1, text: 'पहिलो वाक्य।', speaker: null, corrected: false },
        { id: 's2', start: 1, end: 2, text: 'दोस्रो वाक्य।', speaker: null, corrected: false }
      ]
    },
    shotlist_version: 'v1',
    shotlist: {
      shots: [
        { id: 'sh1', segment_id: 's1', asset: 'broll/red.mp4', in_frame: 0, kind: 'own' },
        { id: 'sh2', segment_id: 's2', asset: 'broll/missing.mp4', in_frame: 0, kind: 'stock' }
      ]
    },
    edit_plan_version: null,
    edit_plan: null,
    missing_shots: [],
    outputs: { edit_plan: false, edl: false, srt: false, missing_shots: false, preview: false },
    preview_available: false,
    fps_options: [24, 25, 30, 50, 60]
  };
}

const builtPlan: EditPlan = {
  schema: 'edit_plan.v1',
  story: 'momo-ad',
  fps: 30,
  out_exclusive: true,
  narration: 'audio/narration.wav',
  total_frames: 60,
  duration_seconds: 2,
  created_at: '2026-12-25T03:00:00Z',
  missing_count: 1,
  clips: [
    {
      id: 'clip_001',
      segment_id: 's1',
      shot_id: 'sh1',
      source: 'broll/red.mp4',
      status: 'ready',
      kind: 'own',
      src_in: 0,
      src_out: 30,
      rec_in: 0,
      rec_out: 30,
      duration_frames: 30,
      description: 'Red slate'
    },
    {
      id: 'clip_002',
      segment_id: 's2',
      shot_id: 'sh2',
      source: 'broll/missing.mp4',
      status: 'missing',
      kind: 'stock',
      src_in: 0,
      src_out: 30,
      rec_in: 30,
      rec_out: 60,
      duration_frames: 30,
      description: 'Missing plate'
    }
  ]
};

describe('AssemblyPanel', () => {
  it('loads transcript/shotlist, saves corrected transcript, builds and shows preview/exports', async () => {
    const fetches = mockFetch((url, init) => {
      if (url === '/api/assembly/momo-ad' && !init?.method) {
        return jsonResponse(makeState());
      }
      if (url === '/api/assembly/momo-ad/transcript' && init?.method === 'PUT') {
        const body = JSON.parse(String(init.body));
        return jsonResponse({ version: 'v2', transcript: body.transcript });
      }
      if (url === '/api/assembly/momo-ad/build' && init?.method === 'POST') {
        return jsonResponse({
          slug: 'momo-ad',
          version: 'v1',
          edit_plan: builtPlan,
          missing_shots: [
            {
              segment_id: 's2',
              shot_id: 'sh2',
              rec_in: 30,
              rec_out: 60,
              duration_frames: 30,
              reason: 'missing asset: broll/missing.mp4',
              text: 'दोस्रो वाक्य।'
            }
          ],
          outputs: {
            version: 'v1',
            edit_plan: 'stories/momo-ad/assembly/edit_plan.v1.json',
            edl: 'stories/momo-ad/assembly/cuts.edl',
            srt: 'stories/momo-ad/assembly/subs.srt',
            missing_shots: 'stories/momo-ad/assembly/missing_shots.md',
            preview: 'stories/momo-ad/assembly/preview.mp4',
            preview_status: 'rendered',
            preview_error: null,
            preview_width: 640,
            preview_height: 360,
            preview_frames: 60,
            preview_expected_frames: 60,
            preview_frame_check: 'ok',
            preview_audio: true,
            preview_audio_verified: true
          },
          preview_available: true,
          transcript_version: null,
          shotlist_version: 'v1'
        });
      }
      return jsonResponse({ detail: `unexpected ${init?.method ?? 'GET'} ${url}` }, 500);
    });

    const { getByTestId, getAllByTestId } = render(AssemblyPanel, {
      props: { slug: 'momo-ad' }
    });

    await waitFor(() => expect(getByTestId('segment-text-0')).toBeTruthy());
    const transcriptArea = getByTestId('segment-text-0') as HTMLTextAreaElement;
    expect(transcriptArea.value).toBe('पहिलो वाक्य।');

    await fireEvent.input(transcriptArea, { target: { value: 'सच्याइएको पहिलो वाक्य।' } });
    await fireEvent.click(getByTestId('save-transcript'));
    await waitFor(() => expect(getByTestId('assembly-panel').textContent).toContain('Saved transcript v2'));

    const saveCall = fetches.calls.find(
      (call) => call.url === '/api/assembly/momo-ad/transcript' && call.init?.method === 'PUT'
    );
    const savedBody = bodyOf(saveCall);
    expect((savedBody.transcript as { segments: { text: string; corrected: boolean }[] }).segments[0]).toMatchObject({
      text: 'सच्याइएको पहिलो वाक्य।',
      corrected: true
    });

    await fireEvent.input(getByTestId('narration-path'), {
      target: { value: 'audio/narration.wav' }
    });
    await fireEvent.click(getByTestId('build-assembly'));
    await waitFor(() => expect(getByTestId('assembly-timeline')).toBeTruthy());

    const buildCall = fetches.calls.find(
      (call) => call.url === '/api/assembly/momo-ad/build' && call.init?.method === 'POST'
    );
    const buildBody = bodyOf(buildCall);
    expect(buildBody).toMatchObject({
      fps: 30,
      narration_path: 'audio/narration.wav',
      render_preview: true,
      preview_width: 640,
      preview_height: 360
    });
    expect((buildBody.shotlist as { shots: unknown[] }).shots).toHaveLength(2);
    expect(
      (buildBody.transcript as { segments: { text: string; corrected: boolean }[] }).segments[0]
    ).toMatchObject({ text: 'सच्याइएको पहिलो वाक्य।', corrected: true });

    const clips = getAllByTestId('timeline-clip');
    expect(clips).toHaveLength(2);
    expect(clips[0].getAttribute('data-kind')).toBe('own');
    expect(clips[1].getAttribute('data-status')).toBe('missing');
    expect(getByTestId('missing-shots').textContent).toContain('missing asset: broll/missing.mp4');
    expect(getByTestId('assembly-preview-status').textContent).toContain('60 / 60 decoded frames');
    expect(getByTestId('assembly-preview-status').textContent).toContain('narration audio verified');
    expect(getByTestId('assembly-preview').getAttribute('src')).toBe(
      '/api/assembly/momo-ad/preview.mp4?v=v1'
    );
    expect(getByTestId('export-edl').getAttribute('href')).toBe(
      '/api/assembly/momo-ad/export?fmt=edl'
    );
    expect(getByTestId('export-srt').getAttribute('href')).toBe(
      '/api/assembly/momo-ad/export?fmt=srt'
    );
    expect((getByTestId('export-fcpxml') as HTMLButtonElement).disabled).toBe(true);
  });

  it('accepts pasted transcript JSON when no transcript version exists yet', async () => {
    const empty = makeState();
    empty.transcript = null;
    empty.transcript_version = null;
    empty.shotlist = { shots: [] };
    empty.shotlist_version = null;
    mockFetch((url) => {
      if (url === '/api/assembly/momo-ad') return jsonResponse(empty);
      return jsonResponse({ detail: 'unexpected' }, 500);
    });

    const { getByTestId } = render(AssemblyPanel, { props: { slug: 'momo-ad' } });
    await waitFor(() => expect(getByTestId('transcript-json')).toBeTruthy());
    await fireEvent.input(getByTestId('transcript-json'), {
      target: {
        value: JSON.stringify({
          language: 'ne',
          segments: [{ start: 0, end: 1, text: 'नयाँ वाक्य।' }]
        })
      }
    });
    await fireEvent.click(getByTestId('apply-transcript-json'));
    await waitFor(() => expect(getByTestId('segment-text-0')).toBeTruthy());
    expect((getByTestId('segment-text-0') as HTMLTextAreaElement).value).toBe('नयाँ वाक्य।');
  });
});
