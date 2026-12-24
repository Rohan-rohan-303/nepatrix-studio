import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, waitFor, within } from '@testing-library/svelte';
import BoardView from './BoardView.svelte';
import type { Story } from '../types';
import { bodyOf, jsonResponse, mockFetch } from '../../test/helpers';

afterEach(() => {
  vi.unstubAllGlobals();
});

function story(overrides: Partial<Story> = {}): Story {
  return {
    slug: 'momo-ad',
    title: 'Momo ad',
    series: 'labs',
    status: 'IDEA',
    priority: 2,
    platforms: ['youtube', 'tiktok'],
    owner: 'rohan',
    gates: {},
    created_at: '2026-12-25T00:00:00Z',
    updated_at: '2026-12-25T00:00:00Z',
    ...overrides
  };
}

describe('BoardView', () => {
  it('renders columns, story cards, series, platforms, and gate badges', () => {
    const { getByTestId, getByText, getByTitle } = render(BoardView, {
      props: {
        stories: [
          story({ gates: { facts_verified: true } }),
          story({
            slug: 'killed',
            title: 'Old idea',
            series: 'archive',
            status: 'KILLED',
            platforms: ['facebook'],
            killed_reason: 'Duplicate'
          })
        ],
        reload: vi.fn()
      }
    });

    expect(getByTestId('board-columns')).toBeInTheDocument();
    expect(getByTestId('column-IDEA')).toHaveTextContent('Momo ad');
    expect(getByTestId('column-KILLED')).toHaveTextContent('Old idea');
    expect(getByTestId('column-KILLED')).toHaveTextContent('Killed: Duplicate');
    const ideaColumn = within(getByTestId('column-IDEA'));
    expect(ideaColumn.getByText('labs')).toBeInTheDocument();
    expect(ideaColumn.getByTitle('YouTube')).toBeInTheDocument();
    expect(ideaColumn.getByTitle('TikTok')).toBeInTheDocument();
    expect(ideaColumn.getByTitle('Facts: approved')).toBeInTheDocument();
    expect(ideaColumn.getByTitle('Script: not approved')).toBeInTheDocument();
    expect(getByTestId('column-SCRIPTING')).toHaveTextContent('Gate: facts verified');
  });

  it('shows server gate reasons when a move is blocked', async () => {
    const reload = vi.fn(async () => {});
    const { calls } = mockFetch(() =>
      jsonResponse(
        { detail: { code: 'gate_blocked', reasons: ['facts_verified must be true'] } },
        409
      )
    );
    const { getByLabelText, findByRole } = render(BoardView, {
      props: { stories: [story()], reload }
    });

    const select = getByLabelText('Move Momo ad');
    await fireEvent.change(select, { target: { value: 'SCRIPTING' } });

    const alert = await findByRole('alert');
    expect(alert).toHaveTextContent('facts_verified must be true');
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toBe('/api/stories/momo-ad/move');
    expect(calls[0].init?.method).toBe('POST');
    expect(bodyOf(calls[0])).toEqual({ status: 'SCRIPTING' });
    expect(reload).not.toHaveBeenCalled();
    expect((select as HTMLSelectElement).value).toBe('IDEA');
  });

  it('moves a story and reloads on success', async () => {
    const reload = vi.fn(async () => {});
    const { calls } = mockFetch(() => jsonResponse(story({ status: 'RECORDING' })));
    const { getByLabelText, findByRole } = render(BoardView, {
      props: { stories: [story()], reload }
    });

    await fireEvent.change(getByLabelText('Move Momo ad'), {
      target: { value: 'RECORDING' }
    });

    await waitFor(() => expect(reload).toHaveBeenCalledTimes(1));
    expect(calls[0].url).toBe('/api/stories/momo-ad/move');
    expect(bodyOf(calls[0])).toEqual({ status: 'RECORDING' });
    expect(await findByRole('status')).toHaveTextContent('Moved momo-ad to RECORDING');
  });

  it('moves on drag-and-drop into a column', async () => {
    const reload = vi.fn(async () => {});
    const { calls } = mockFetch(() => jsonResponse(story({ status: 'SHORTLISTED' })));
    const { getByTestId } = render(BoardView, {
      props: { stories: [story()], reload }
    });

    await fireEvent.drop(getByTestId('column-SHORTLISTED'), {
      dataTransfer: { getData: () => 'momo-ad' }
    });

    await waitFor(() => expect(reload).toHaveBeenCalledTimes(1));
    expect(calls[0].url).toBe('/api/stories/momo-ad/move');
    expect(bodyOf(calls[0])).toEqual({ status: 'SHORTLISTED' });
  });

  it('creates a new story from the modal form', async () => {
    const reload = vi.fn(async () => {});
    const { calls } = mockFetch(() =>
      jsonResponse(story({ slug: 'new-topic', title: 'New topic' }), 201)
    );
    const { getByRole, getByLabelText, findByRole } = render(BoardView, {
      props: { stories: [], reload }
    });

    await fireEvent.click(getByRole('button', { name: '+ New story' }));
    await fireEvent.input(getByLabelText('Slug'), { target: { value: 'new-topic' } });
    await fireEvent.input(getByLabelText('Title'), { target: { value: 'New topic' } });
    await fireEvent.input(getByLabelText('Series'), { target: { value: 'explainers' } });
    await fireEvent.input(getByLabelText('Platforms (comma separated)'), {
      target: { value: 'youtube, tiktok' }
    });
    await fireEvent.input(getByLabelText('Priority'), { target: { value: '3' } });
    await fireEvent.click(getByRole('button', { name: 'Create story' }));

    await waitFor(() => expect(reload).toHaveBeenCalledTimes(1));
    expect(calls[0].url).toBe('/api/stories');
    expect(calls[0].init?.method).toBe('POST');
    expect(bodyOf(calls[0])).toEqual({
      slug: 'new-topic',
      title: 'New topic',
      series: 'explainers',
      priority: 3,
      platforms: ['youtube', 'tiktok']
    });
    expect(await findByRole('status')).toHaveTextContent('Story created: new-topic');
  });

  it('shows create errors and keeps the modal open', async () => {
    const reload = vi.fn(async () => {});
    mockFetch(() =>
      jsonResponse({ detail: 'A story with this slug already exists' }, 409)
    );
    const { getByRole, getByLabelText, findByRole } = render(BoardView, {
      props: { stories: [], reload }
    });

    await fireEvent.click(getByRole('button', { name: '+ New story' }));
    await fireEvent.input(getByLabelText('Slug'), { target: { value: 'momo-ad' } });
    await fireEvent.input(getByLabelText('Title'), { target: { value: 'Momo ad' } });
    await fireEvent.click(getByRole('button', { name: 'Create story' }));

    expect(await findByRole('alert')).toHaveTextContent('already exists');
    expect(getByRole('dialog', { name: 'New story' })).toBeInTheDocument();
    expect(reload).not.toHaveBeenCalled();
  });

  it('requires a reason before killing a story', async () => {
    const reload = vi.fn(async () => {});
    const { calls } = mockFetch(() => jsonResponse(story({ status: 'KILLED' })));
    const { getByRole, getByLabelText, findByRole } = render(BoardView, {
      props: { stories: [story()], reload }
    });

    await fireEvent.click(getByRole('button', { name: 'Kill' }));
    expect(getByRole('dialog', { name: 'Kill story' })).toBeInTheDocument();

    await fireEvent.click(getByRole('button', { name: 'Confirm kill' }));
    expect(await findByRole('alert')).toHaveTextContent('A reason is required');
    expect(calls).toHaveLength(0);

    await fireEvent.input(getByLabelText('Reason'), {
      target: { value: 'Already covered last week' }
    });
    await fireEvent.click(getByRole('button', { name: 'Confirm kill' }));

    await waitFor(() => expect(reload).toHaveBeenCalledTimes(1));
    expect(calls[0].url).toBe('/api/stories/momo-ad/move');
    expect(bodyOf(calls[0])).toEqual({
      status: 'KILLED',
      reason: 'Already covered last week'
    });
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it('opens the kill dialog when dropped on the KILLED column', async () => {
    const reload = vi.fn(async () => {});
    mockFetch(() => jsonResponse(story()));
    const { getByTestId, getByRole } = render(BoardView, {
      props: { stories: [story()], reload }
    });

    await fireEvent.drop(getByTestId('column-KILLED'), {
      dataTransfer: { getData: () => 'momo-ad' }
    });

    expect(getByRole('dialog', { name: 'Kill story' })).toBeInTheDocument();
    expect(reload).not.toHaveBeenCalled();
  });
});
