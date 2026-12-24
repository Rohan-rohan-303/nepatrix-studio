import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, waitFor, within } from '@testing-library/svelte';
import ScriptsPanel from './ScriptsPanel.svelte';
import type { Script, ScriptVersion } from '../types';
import { bodyOf, jsonResponse, mockFetch } from '../../test/helpers';

afterEach(() => {
  vi.unstubAllGlobals();
});

function script(overrides: Partial<Script> = {}): Script {
  return {
    platform: 'tiktok',
    language: 'ne',
    hook: 'Old hook',
    beats: [
      { name: 'Hook', text: 'Hook beat' },
      { name: 'Close', text: 'Close beat' }
    ],
    text: 'Old body words here',
    word_count: 4,
    est_duration: 1.6,
    based_on: null,
    ...overrides
  };
}

const SCRIPTS: ScriptVersion[] = [
  { version: 'v1', script: script() },
  {
    version: 'v2',
    script: script({
      hook: 'New hook',
      text: 'New body words here',
      based_on: 'result-1'
    })
  }
];

describe('ScriptsPanel', () => {
  it('lists versions, runs a diff, and renders added/removed lines', async () => {
    const { calls } = mockFetch(() =>
      jsonResponse({
        a: 'v1',
        b: 'v2',
        unified: '--- script.v1.json\\n+++ script.v2.json',
        lines: [
          { kind: 'meta', text: '--- script.v1.json' },
          { kind: 'remove', text: 'Old hook' },
          { kind: 'add', text: 'New hook' },
          { kind: 'equal', text: 'same line' }
        ]
      })
    );
    const { container, getByLabelText, getAllByTestId, getByRole, findByText } = render(
      ScriptsPanel,
      { props: { slug: 'momo-ad', scripts: SCRIPTS } }
    );

    expect(getAllByTestId('script-version')).toHaveLength(2);
    expect(getByLabelText('Base version')).toHaveValue('v1');
    expect(getByLabelText('Compare version')).toHaveValue('v2');

    await fireEvent.click(getByRole('button', { name: 'Compare' }));
    expect(await findByText('1 added · 1 removed')).toBeInTheDocument();
    expect(calls[0].url).toBe('/api/stories/momo-ad/diff?a=v1&b=v2');

    const diffPanel = within(container).getByTestId('script-diff');
    const removed = diffPanel.querySelector('[data-kind="remove"]');
    const added = diffPanel.querySelector('[data-kind="add"]');
    expect(removed).toHaveTextContent('Old hook');
    expect(added).toHaveTextContent('New hook');
  });

  it('shows diff API errors', async () => {
    mockFetch(() => jsonResponse({ detail: 'Script v9 not found' }, 404));
    const { getByRole, findByRole } = render(ScriptsPanel, {
      props: { slug: 'momo-ad', scripts: SCRIPTS }
    });

    await fireEvent.click(getByRole('button', { name: 'Compare' }));
    expect(await findByRole('alert')).toHaveTextContent('Script v9 not found');
  });

  it('loads a version into the editor and saves a new version', async () => {
    const changed = vi.fn();
    const { calls } = mockFetch((url, init) => {
      if (init?.method === 'POST') {
        return jsonResponse({ version: 'v3', script: script({ text: 'one two three four five' }) }, 201);
      }
      return jsonResponse({ a: 'v1', b: 'v2', unified: '', lines: [] });
    });
    const { component, container, getByLabelText, getByRole, findByRole } = render(ScriptsPanel, {
      props: { slug: 'momo-ad', scripts: SCRIPTS }
    });
    component.$on('changed', changed);

    await fireEvent.click(getByRole('button', { name: 'Load v2 into editor' }));
    expect(getByLabelText('Script text')).toHaveValue('New body words here');
    expect(getByLabelText('Hook')).toHaveValue('New hook');
    expect(getByLabelText('Based on (optional)')).toHaveValue('result-1');
    expect(getByLabelText('Beat Hook')).toHaveValue('Hook beat');
    expect(getByLabelText('Beat Close')).toHaveValue('Close beat');
    expect(container.textContent).toContain('4');

    await fireEvent.input(getByLabelText('Script text'), {
      target: { value: 'one two three four five' }
    });
    await waitFor(() => expect(container.textContent).toContain('~2.0s'));
    expect(container.textContent).toContain('5');

    await fireEvent.click(getByRole('button', { name: 'Save new version' }));
    await waitFor(() => expect(changed).toHaveBeenCalledTimes(1));
    expect(calls[0].url).toBe('/api/stories/momo-ad/scripts');
    expect(calls[0].init?.method).toBe('POST');
    const body = bodyOf(calls[0]);
    expect(body.platform).toBe('tiktok');
    expect(body.language).toBe('ne');
    expect(body.hook).toBe('New hook');
    expect(body.text).toBe('one two three four five');
    expect(body.based_on).toBe('result-1');
    const beats = body.beats as { name: string; text: string }[];
    expect(beats).toHaveLength(5);
    expect(beats.find((beat) => beat.name === 'Hook')?.text).toBe('Hook beat');
    expect(beats.find((beat) => beat.name === 'Close')?.text).toBe('Close beat');
    expect(await findByRole('status')).toHaveTextContent('Saved v3');
  });

  it('starts blank, reports API validation errors, and renders the empty state', async () => {
    const changed = vi.fn();
    mockFetch(() =>
      jsonResponse([{ loc: ['body', 'text'], msg: 'Script text is required' }], 422)
    );
    const { component, getByLabelText, getByRole, findByRole, getByText } = render(
      ScriptsPanel,
      { props: { slug: 'momo-ad', scripts: [] } }
    );
    component.$on('changed', changed);

    expect(getByText(/No script versions yet/)).toBeInTheDocument();
    expect(getByRole('button', { name: 'Compare' })).toBeDisabled();

    await fireEvent.input(getByLabelText('Script text'), {
      target: { value: 'First draft' }
    });
    await fireEvent.click(getByRole('button', { name: 'Save new version' }));

    expect(await findByRole('alert')).toHaveTextContent('text: Script text is required');
    expect(changed).not.toHaveBeenCalled();

    await fireEvent.click(getByRole('button', { name: 'Start blank editor' }));
    expect(getByLabelText('Script text')).toHaveValue('');
  });

  it('strips based_on when it is blank', async () => {
    const { calls } = mockFetch(() =>
      jsonResponse({ version: 'v1', script: script() }, 201)
    );
    const { getByLabelText, getByRole } = render(ScriptsPanel, {
      props: { slug: 'momo-ad', scripts: [] }
    });

    await fireEvent.input(getByLabelText('Script text'), {
      target: { value: 'A complete first script.' }
    });
    await fireEvent.click(getByRole('button', { name: 'Save new version' }));
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(bodyOf(calls[0]).based_on).toBeNull();
    expect(bodyOf(calls[0]).hook).toBe('');
  });
});
