import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, waitFor } from '@testing-library/svelte';
import JobsView from './JobsView.svelte';
import type { Job, JobDetail, Story } from '../types';
import { bodyOf, jsonResponse, mockFetch } from '../../test/helpers';

afterEach(() => {
  vi.unstubAllGlobals();
});

function makeJob(overrides: Partial<Job> = {}): Job {
  return {
    id: '2026-12-25T0000_script.draft_momo-ad_1111',
    schema: 'job.v1',
    type: 'script.draft',
    story: 'stories/momo-ad',
    inputs: [],
    prompt: null,
    params: {},
    output_schema: 'schemas/script.v1.json',
    constraints: { no_new_facts: true, max_cost_npr: 0, needs_gpu: false },
    created_at: '2026-12-25T00:00:00Z',
    status: 'open',
    claim: null,
    ...overrides
  };
}

function makeStory(): Story {
  return {
    slug: 'momo-ad',
    title: 'Momo ad',
    series: 'labs',
    status: 'SCRIPTING',
    priority: 1,
    platforms: ['tiktok'],
    owner: 'rohan',
    gates: { facts_verified: true },
    created_at: '2026-12-25T00:00:00Z',
    updated_at: '2026-12-25T00:00:00Z'
  };
}

describe('JobsView', () => {
  it('filters jobs by state tab', async () => {
    const { getAllByTestId, getByRole } = render(JobsView, {
      props: {
        jobs: [
          makeJob({ id: 'job-open', status: 'open' }),
          makeJob({ id: 'job-done', status: 'done' })
        ],
        stories: [makeStory()]
      }
    });

    expect(getAllByTestId('job-row')).toHaveLength(2);
    await fireEvent.click(getByRole('tab', { name: 'Done' }));
    expect(getAllByTestId('job-row')).toHaveLength(1);
    expect(getAllByTestId('job-row')[0].textContent).toContain('job-done');
  });

  it('loads context pack and imports a chat result', async () => {
    const job = makeJob({ id: 'job-chat' });
    const detail: JobDetail = { job, result: null, diff: null };
    const fetchMock = mockFetch((url, init) => {
      if (url === '/api/jobs/job-chat' && (!init?.method || init.method === 'GET')) {
        return jsonResponse(detail);
      }
      if (url === '/api/jobs/job-chat/context-pack') {
        return new Response('# NEPATRIX JOB job-chat\n\n## Rules\n- No new facts.', {
          status: 200,
          headers: { 'Content-Type': 'text/markdown' }
        });
      }
      if (url === '/api/jobs/job-chat/import-result' && init?.method === 'POST') {
        return jsonResponse({
          job: makeJob({ id: 'job-chat', status: 'done' }),
          result: {
            job_id: 'job-chat',
            schema: 'result.v1',
            runner: 'chat:gemini',
            model: 'gemini',
            produced_at: '2026-12-25T01:00:00Z',
            output: { text: 'ok' },
            artifacts: [],
            cost: { npr: 0 }
          },
          schema_valid: true
        });
      }
      return jsonResponse({ detail: `unexpected ${url}` }, 500);
    });

    const { getByTestId, getByRole, getByPlaceholderText } = render(JobsView, {
      props: { jobs: [job], stories: [makeStory()] }
    });

    await fireEvent.click(getByTestId('job-row'));
    await waitFor(() => expect(getByRole('button', { name: 'Export context pack' })).toBeTruthy());

    await fireEvent.click(getByRole('button', { name: 'Export context pack' }));
    await waitFor(() => expect(getByTestId('context-pack').textContent).toContain('# NEPATRIX JOB job-chat'));

    await fireEvent.input(getByPlaceholderText('e.g. gemini-chat'), { target: { value: 'gemini' } });
    await fireEvent.input(getByPlaceholderText('Paste the response from your chat model…'), {
      target: { value: '{"text": "ok"}' }
    });
    await fireEvent.click(getByRole('button', { name: 'Import result' }));

    await waitFor(() => {
      const importCall = fetchMock.calls.find((call) => call.url === '/api/jobs/job-chat/import-result');
      expect(importCall).toBeTruthy();
      expect(bodyOf(importCall)).toEqual({ text: '{"text": "ok"}', model: 'gemini' });
    });
  });

  it('displays diff and accepts or rejects a result with reopen', async () => {
    const job = makeJob({ id: 'job-rev', status: 'done' });
    const detail: JobDetail = {
      job,
      result: {
        job_id: 'job-rev',
        schema: 'result.v1',
        runner: 'agent:local',
        model: 'free',
        produced_at: '2026-12-25T01:00:00Z',
        output: { text: 'new' },
        artifacts: [],
        cost: { npr: 0 }
      },
      diff: {
        a: 'v1',
        b: 'proposed',
        unified: '--- v1\n+++ proposed\n-old\n+new',
        lines: [
          { kind: 'remove', text: 'old' },
          { kind: 'add', text: 'new' }
        ]
      }
    };

    const fetchMock = mockFetch((url, init) => {
      if (url === '/api/jobs/job-rev') return jsonResponse(detail);
      if (url === '/api/results/job-rev/accept' && init?.method === 'POST') {
        return jsonResponse({
          result: { ...detail.result, review: { status: 'accepted', reviewed_at: '2026-12-25T02:00:00Z', accepted_path: 'stories/momo-ad/scripts/script.v2.json' } },
          accepted_path: 'stories/momo-ad/scripts/script.v2.json'
        });
      }
      if (url === '/api/results/job-rev/reject' && init?.method === 'POST') {
        return jsonResponse({
          result: { ...detail.result, review: { status: 'rejected', reason: 'tone off', reviewed_at: '2026-12-25T02:00:00Z' } },
          job: makeJob({ id: 'job-rev', status: 'open' })
        });
      }
      return jsonResponse({ detail: `unexpected ${url}` }, 500);
    });

    const { getByTestId, getByRole, getByLabelText } = render(JobsView, {
      props: { jobs: [job], stories: [makeStory()] }
    });

    await fireEvent.click(getByTestId('job-row'));
    await waitFor(() => expect(getByTestId('result-review')).toBeTruthy());
    expect(getByTestId('script-diff').textContent).toContain('v1 → proposed');

    await fireEvent.input(getByLabelText('Rejection reason'), { target: { value: 'tone off' } });
    await fireEvent.click(getByLabelText('Reopen job'));
    await fireEvent.click(getByRole('button', { name: 'Reject' }));

    await waitFor(() => {
      const rejectCall = fetchMock.calls.find((call) => call.url === '/api/results/job-rev/reject');
      expect(rejectCall).toBeTruthy();
      expect(bodyOf(rejectCall)).toEqual({ reason: 'tone off', reopen: true });
    });

    await fireEvent.click(getByRole('button', { name: 'Accept' }));
    await waitFor(() => {
      const acceptCall = fetchMock.calls.find((call) => call.url === '/api/results/job-rev/accept');
      expect(acceptCall).toBeTruthy();
    });
  });

  it('requires confirmation before exporting a confidential story context pack', async () => {
    const job = makeJob({ id: 'job-secret' });
    const detail: JobDetail = { job, result: null, diff: null };
    const fetchMock = mockFetch((url) => {
      if (url === '/api/jobs/job-secret') return jsonResponse(detail);
      if (url === '/api/jobs/job-secret/context-pack') {
        return jsonResponse(
          { detail: { message: 'Story is confidential', code: 'confidential' } },
          409
        );
      }
      if (url === '/api/jobs/job-secret/context-pack?confirm_confidential=true') {
        return new Response('# NEPATRIX JOB job-secret\n\nsecret facts', {
          status: 200,
          headers: { 'Content-Type': 'text/markdown' }
        });
      }
      return jsonResponse({ detail: `unexpected ${url}` }, 500);
    });

    const { getByTestId, getByRole } = render(JobsView, {
      props: { jobs: [job], stories: [{ ...makeStory(), confidential: true }] }
    });

    await fireEvent.click(getByTestId('job-row'));
    await waitFor(() => expect(getByRole('button', { name: 'Export context pack' })).toBeTruthy());
    await fireEvent.click(getByRole('button', { name: 'Export context pack' }));
    await waitFor(() => expect(getByTestId('confidential-confirm')).toBeTruthy());

    await fireEvent.click(getByRole('button', { name: 'Confirm and export' }));
    await waitFor(() => expect(getByTestId('context-pack').textContent).toContain('secret facts'));
    expect(
      fetchMock.calls.some(
        (call) => call.url === '/api/jobs/job-secret/context-pack?confirm_confidential=true'
      )
    ).toBe(true);
  });

  it('tags unverified claims and lets a reviewer check them off', async () => {
    const job = makeJob({ id: 'job-claims', status: 'done' });
    const result = {
      job_id: 'job-claims',
      schema: 'result.v1' as const,
      runner: 'chat:gemini',
      model: 'gemini',
      produced_at: '2026-12-25T01:00:00Z',
      output: { text: 'Momo shop opened in 2024.' },
      artifacts: [],
      cost: { npr: 0 },
      claims: [
        { id: 'claim_abc123', text: 'Momo shop opened in 2024.', status: 'unverified' as const }
      ]
    };
    const detail: JobDetail = { job, result, diff: null };
    const fetchMock = mockFetch((url, init) => {
      if (url === '/api/jobs/job-claims') return jsonResponse(detail);
      if (url === '/api/results/job-claims/claims/claim_abc123' && init?.method === 'POST') {
        return jsonResponse({
          result: {
            ...result,
            claims: [
              {
                ...result.claims[0],
                status: 'verified',
                verified_at: '2026-12-25T02:00:00Z'
              }
            ]
          }
        });
      }
      return jsonResponse({ detail: `unexpected ${url}` }, 500);
    });

    const { getByTestId, getByRole } = render(JobsView, {
      props: { jobs: [job], stories: [makeStory()] }
    });

    await fireEvent.click(getByTestId('job-row'));
    await waitFor(() => expect(getByTestId('claims-summary').textContent).toContain('1 unverified'));
    expect(getByTestId('claim-row').textContent).toContain('Momo shop opened in 2024.');

    await fireEvent.click(getByRole('button', { name: 'Mark checked' }));
    await waitFor(() => expect(getByTestId('claims-summary').textContent).toContain('all checked'));
    const call = fetchMock.calls.find(
      (c) => c.url === '/api/results/job-claims/claims/claim_abc123' && c.init?.method === 'POST'
    );
    expect(bodyOf(call)).toEqual({ verified: true });
  });

  it('creates a new job from the modal', async () => {
    const fetchMock = mockFetch((url, init) => {
      if (url === '/api/jobs' && init?.method === 'POST') {
        return jsonResponse(makeJob({ id: 'job-new' }), 201);
      }
      if (url === '/api/jobs/job-new') {
        return jsonResponse({ job: makeJob({ id: 'job-new' }), result: null, diff: null });
      }
      return jsonResponse({ detail: `unexpected ${url}` }, 500);
    });

    const { getByRole, getByText } = render(JobsView, {
      props: { jobs: [], stories: [makeStory()] }
    });

    await fireEvent.click(getByRole('button', { name: '+ New job' }));
    await fireEvent.click(getByRole('button', { name: 'Create job' }));

    await waitFor(() => {
      const postCall = fetchMock.calls.find((call) => call.url === '/api/jobs' && call.init?.method === 'POST');
      expect(postCall).toBeTruthy();
      expect(bodyOf(postCall)).toMatchObject({ type: 'script.draft', params: {} });
    });
    await waitFor(() => expect(getByText('job-new')).toBeTruthy());
  });
});
