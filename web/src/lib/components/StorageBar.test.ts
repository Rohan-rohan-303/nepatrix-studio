import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, waitFor } from '@testing-library/svelte';
import StorageBar from './StorageBar.svelte';
import type { StorageEntry } from '../types';
import { bodyOf, jsonResponse, mockFetch } from '../../test/helpers';

afterEach(() => {
  vi.unstubAllGlobals();
});

function entry(overrides: Partial<StorageEntry> = {}): StorageEntry {
  return {
    sha256: 'a'.repeat(64),
    path: 'stories/momo-ad/clip.mp4',
    state: 'local',
    size: 1024,
    local_exists: true,
    local_hash_matches: true,
    changed: false,
    missing_local: false,
    pinned: false,
    locked_by: null,
    ...overrides
  };
}

const ENTRIES: StorageEntry[] = [
  entry({ sha256: 'a'.repeat(64), path: 'stories/momo-ad/hot.mp4', state: 'local', size: 1024 }),
  entry({
    sha256: 'b'.repeat(64),
    path: 'stories/momo-ad/warm.mp4',
    state: 'warm',
    size: 2048
  }),
  entry({
    sha256: 'c'.repeat(64),
    path: 'stories/momo-ad/cold.mp4',
    state: 'cold',
    size: 4096,
    local_exists: false
  })
];

describe('StorageBar', () => {
  it('shows hot/warm/cold segments, asset states, and totals', () => {
    const { getByLabelText, getByText, getAllByText } = render(StorageBar, {
      props: { slug: 'momo-ad', entries: ENTRIES }
    });

    expect(getByLabelText('Storage mix: 1 hot, 1 warm, 1 cold')).toBeInTheDocument();
    expect(getByText(/Hot 1/)).toBeInTheDocument();
    expect(getByText(/Warm 1/)).toBeInTheDocument();
    expect(getByText(/Cold 1/)).toBeInTheDocument();
    expect(getByText('hot.mp4', { exact: false })).toBeInTheDocument();
    expect(getAllByText('Hot')).toHaveLength(1);
    expect(getAllByText('Warm')).toHaveLength(1);
    expect(getAllByText('Cold')).toHaveLength(1);
    expect(getByText('7.00 KB', { exact: false })).toBeInTheDocument();
  });

  it('pulls cold assets and emits changed', async () => {
    const changed = vi.fn();
    const { calls } = mockFetch(() => jsonResponse({ ok: true }));
    const { component, getByRole, findByRole } = render(StorageBar, {
      props: { slug: 'momo-ad', entries: ENTRIES }
    });
    component.$on('changed', changed);

    await fireEvent.click(getByRole('button', { name: 'Pull' }));
    await waitFor(() => expect(changed).toHaveBeenCalledTimes(1));
    expect(calls[0].url).toBe('/api/storage/pull');
    expect(bodyOf(calls[0])).toEqual({ story: 'momo-ad' });
    expect(await findByRole('status')).toHaveTextContent('pull completed');
  });

  it('previews local paths before confirming offload', async () => {
    const changed = vi.fn();
    const { calls } = mockFetch(() => jsonResponse({ ok: true }));
    const { component, getByRole, findByRole, getByText, queryByRole } = render(StorageBar, {
      props: { slug: 'momo-ad', entries: ENTRIES }
    });
    component.$on('changed', changed);

    await fireEvent.click(getByRole('button', { name: 'Offload' }));
    const dialog = getByRole('dialog', { name: 'Offload local copies?' });
    expect(dialog).toHaveTextContent('stories/momo-ad/hot.mp4');
    expect(dialog).toHaveTextContent('stories/momo-ad/warm.mp4');
    expect(calls).toHaveLength(0);

    await fireEvent.click(getByRole('button', { name: 'Confirm offload' }));
    await waitFor(() => expect(changed).toHaveBeenCalledTimes(1));
    expect(calls[0].url).toBe('/api/storage/offload');
    expect(bodyOf(calls[0])).toEqual({ story: 'momo-ad' });
    await waitFor(() => expect(queryByRole('dialog')).not.toBeInTheDocument());
    expect(await findByRole('status')).toHaveTextContent('Offloaded local copies');
  });

  it('shows partial offload failures inside the confirmation dialog', async () => {
    const changed = vi.fn();
    mockFetch(() =>
      jsonResponse(
        {
          detail: {
            message: 'Storage operation offload failed',
            result: { failed: { abcdef123456: 'pinned asset cannot be offloaded' } }
          }
        },
        409
      )
    );
    const { component, getByRole, findByRole } = render(StorageBar, {
      props: { slug: 'momo-ad', entries: ENTRIES }
    });
    component.$on('changed', changed);

    await fireEvent.click(getByRole('button', { name: 'Offload' }));
    await fireEvent.click(getByRole('button', { name: 'Confirm offload' }));

    const alert = await findByRole('alert');
    expect(alert).toHaveTextContent('Storage operation offload failed');
    expect(alert).toHaveTextContent('abcdef12: pinned asset cannot be offloaded');
    expect(getByRole('dialog', { name: 'Offload local copies?' })).toBeInTheDocument();
    expect(changed).not.toHaveBeenCalled();
  });

  it('pins and unpins all assets depending on current state', async () => {
    const first = mockFetch(() => jsonResponse({ ok: true }));
    const { getByRole, rerender } = render(StorageBar, {
      props: { slug: 'momo-ad', entries: ENTRIES }
    });
    await fireEvent.click(getByRole('button', { name: 'Pin all' }));
    await waitFor(() => expect(first.calls).toHaveLength(1));
    expect(first.calls[0].url).toBe('/api/storage/pin');
    expect(bodyOf(first.calls[0])).toEqual({ story: 'momo-ad' });
    await waitFor(() => expect(getByRole('button', { name: 'Pin all' })).toBeEnabled());

    const pinned = ENTRIES.map((item) => ({ ...item, pinned: true }));
    const second = mockFetch(() => jsonResponse({ ok: true }));
    await rerender({ slug: 'momo-ad', entries: pinned });
    await fireEvent.click(getByRole('button', { name: 'Unpin all' }));
    await waitFor(() => expect(second.calls).toHaveLength(1));
    expect(second.calls[0].url).toBe('/api/storage/unpin');
  });

  it('disables actions when there are no assets', () => {
    const { getByRole, getByText } = render(StorageBar, {
      props: { slug: 'momo-ad', entries: [] }
    });

    expect(getByRole('button', { name: 'Pull' })).toBeDisabled();
    expect(getByRole('button', { name: 'Offload' })).toBeDisabled();
    expect(getByRole('button', { name: 'Pin all' })).toBeDisabled();
    expect(getByText(/No manifest assets/)).toBeInTheDocument();
  });

  it('shows pinned and locked indicators', () => {
    const { getByLabelText } = render(StorageBar, {
      props: {
        slug: 'momo-ad',
        entries: [entry({ pinned: true, locked_by: 'assembly-run' })]
      }
    });
    expect(getByLabelText('Pinned')).toBeInTheDocument();
    expect(getByLabelText('Locked by assembly-run')).toBeInTheDocument();
  });
});
