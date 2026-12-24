import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, waitFor } from '@testing-library/svelte';
import SourcesPanel from './SourcesPanel.svelte';
import type { Source } from '../types';
import { bodyOf, jsonResponse, mockFetch } from '../../test/helpers';

afterEach(() => {
  vi.unstubAllGlobals();
});

const source: Source = {
  url: 'https://example.com/report',
  publisher: 'Example News',
  published_at: '2026-12-20',
  type: 'primary',
  verified: true,
  notes: 'Owner interview'
};

describe('SourcesPanel', () => {
  it('adds, edits, removes, and saves sources', async () => {
    const changed = vi.fn();
    const { calls } = mockFetch(() =>
      jsonResponse({ sources: [source], facts: '' })
    );
    const { component, getAllByTestId, getByLabelText, getByRole, findByRole } = render(
      SourcesPanel,
      { props: { slug: 'momo-ad', sources: [source], facts: '' } }
    );
    component.$on('changed', changed);

    expect(getAllByTestId('source-row')).toHaveLength(1);
    await fireEvent.click(getByRole('button', { name: '+ Add source' }));
    expect(getAllByTestId('source-row')).toHaveLength(2);

    await fireEvent.input(getByLabelText('Source 2 URL'), {
      target: { value: ' https://example.org/second ' }
    });
    await fireEvent.input(getByLabelText('Source 2 publisher'), {
      target: { value: ' Second Publisher ' }
    });
    await fireEvent.input(getByLabelText('Source 2 published at'), {
      target: { value: '2026-12-21' }
    });
    await fireEvent.change(getByLabelText('Source 2 type'), {
      target: { value: 'secondary' }
    });
    await fireEvent.click(getByLabelText('Source 2 verified'));
    await fireEvent.input(getByLabelText('Source 2 notes'), {
      target: { value: ' Second note ' }
    });

    await fireEvent.click(getByRole('button', { name: 'Save sources' }));
    await waitFor(() => expect(changed).toHaveBeenCalledTimes(1));
    expect(calls[0].url).toBe('/api/stories/momo-ad/sources');
    expect(calls[0].init?.method).toBe('PUT');
    expect(bodyOf(calls[0])).toEqual({
      sources: [
        {
          url: 'https://example.com/report',
          publisher: 'Example News',
          published_at: '2026-12-20',
          type: 'primary',
          verified: true,
          notes: 'Owner interview'
        },
        {
          url: 'https://example.org/second',
          publisher: 'Second Publisher',
          published_at: '2026-12-21',
          type: 'secondary',
          verified: true,
          notes: 'Second note'
        }
      ]
    });
    expect(await findByRole('status')).toHaveTextContent('Sources saved.');

    await fireEvent.click(getByRole('button', { name: 'Remove source 1' }));
    expect(getAllByTestId('source-row')).toHaveLength(1);
    expect(getByLabelText('Source 1 URL')).toHaveValue('https://example.org/second');
  });

  it('normalizes empty optional values to null', async () => {
    const { calls } = mockFetch(() => jsonResponse({ sources: [], facts: '' }));
    const { getByLabelText, getByRole } = render(SourcesPanel, {
      props: {
        slug: 'momo-ad',
        sources: [{ ...source, published_at: '   ', notes: '  ' }],
        facts: ''
      }
    });

    await fireEvent.click(getByRole('button', { name: 'Save sources' }));
    await waitFor(() => expect(calls).toHaveLength(1));
    const saved = (bodyOf(calls[0]).sources as Source[])[0];
    expect(saved.published_at).toBeNull();
    expect(saved.notes).toBeNull();
  });

  it('saves facts markdown', async () => {
    const changed = vi.fn();
    const { calls } = mockFetch((_url, init) => {
      if (init?.method === 'PUT') return jsonResponse({ facts: '# Facts\n\n- Verified' });
      return jsonResponse({});
    });
    const { component, getByLabelText, getByRole, findByRole } = render(SourcesPanel, {
      props: { slug: 'momo-ad', sources: [], facts: '' }
    });
    component.$on('changed', changed);

    await fireEvent.input(getByLabelText('Facts markdown'), {
      target: { value: '# Facts\n\n- Verified' }
    });
    await fireEvent.click(getByRole('button', { name: 'Save facts' }));

    await waitFor(() => expect(changed).toHaveBeenCalledTimes(1));
    expect(calls[0].url).toBe('/api/stories/momo-ad/facts');
    expect(calls[0].init?.method).toBe('PUT');
    expect(bodyOf(calls[0])).toEqual({ facts: '# Facts\n\n- Verified' });
    expect(await findByRole('status')).toHaveTextContent('Facts saved.');
  });

  it('shows source validation errors from the API', async () => {
    mockFetch(() =>
      jsonResponse(
        {
          detail: {
            message: 'Sources validation failed',
            errors: ['$.sources[0].url: is too short']
          }
        },
        422
      )
    );
    const { getByLabelText, getByRole, findByRole } = render(SourcesPanel, {
      props: {
        slug: 'momo-ad',
        sources: [{ ...source, url: '' }],
        facts: ''
      }
    });

    await fireEvent.click(getByRole('button', { name: 'Save sources' }));
    expect(await findByRole('alert')).toHaveTextContent(
      'Sources validation failed: $.sources[0].url: is too short'
    );
    expect(getByLabelText('Source 1 URL')).toHaveValue('');
  });

  it('renders the empty sources state', () => {
    const { getByText } = render(SourcesPanel, {
      props: { slug: 'momo-ad', sources: [], facts: '' }
    });
    expect(getByText(/No sources yet/)).toBeInTheDocument();
  });
});
