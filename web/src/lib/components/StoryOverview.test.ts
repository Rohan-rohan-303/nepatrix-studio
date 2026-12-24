import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, waitFor } from '@testing-library/svelte';
import StoryOverview from './StoryOverview.svelte';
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
    confidential: false,
    created_at: '2026-12-25T00:00:00Z',
    updated_at: '2026-12-25T00:00:00Z',
    ...overrides
  };
}

describe('StoryOverview', () => {
  it('shows metadata and saves edited fields plus gates', async () => {
    const original = story({
      gates: { facts_verified: true, script_approved: false, publish_review: false }
    });
    const changed = vi.fn();
    const { calls } = mockFetch(() =>
      jsonResponse({ ...original, title: 'Momo explainer', updated_at: '2026-12-25T01:00:00Z' })
    );
    const { component, getByLabelText, getByRole, findByRole, getByText } = render(
      StoryOverview,
      { props: { story: original } }
    );
    component.$on('changed', changed);

    expect(getByText('Momo ad')).toBeInTheDocument();
    expect(getByLabelText('Title')).toHaveValue('Momo ad');
    expect(getByLabelText('Facts verified')).toBeChecked();
    expect(getByLabelText('Script approved')).not.toBeChecked();
    expect(getByLabelText('Publish review')).not.toBeChecked();

    await fireEvent.input(getByLabelText('Title'), { target: { value: 'Momo explainer' } });
    await fireEvent.input(getByLabelText('Platforms (comma separated)'), {
      target: { value: 'youtube, tiktok, instagram' }
    });
    await fireEvent.input(getByLabelText('Priority'), { target: { value: '5' } });
    await fireEvent.click(getByLabelText('Script approved'));
    await fireEvent.click(getByLabelText('Confidential story'));
    await fireEvent.click(getByRole('button', { name: 'Save changes' }));

    await waitFor(() => expect(changed).toHaveBeenCalledTimes(1));
    expect(calls[0].url).toBe('/api/stories/momo-ad');
    expect(calls[0].init?.method).toBe('PATCH');
    expect(bodyOf(calls[0])).toEqual({
      title: 'Momo explainer',
      series: 'labs',
      owner: 'rohan',
      priority: 5,
      platforms: ['youtube', 'tiktok', 'instagram'],
      confidential: true,
      gates: { facts_verified: true, script_approved: true, publish_review: false }
    });
    expect(await findByRole('status')).toHaveTextContent('Overview saved.');
  });

  it('validates required fields before calling the API', async () => {
    const { calls } = mockFetch(() => jsonResponse(story()));
    const { getByLabelText, getByRole, findByRole } = render(StoryOverview, {
      props: { story: story() }
    });

    await fireEvent.input(getByLabelText('Title'), { target: { value: '   ' } });
    await fireEvent.click(getByRole('button', { name: 'Save changes' }));

    expect(await findByRole('alert')).toHaveTextContent('Title is required.');
    expect(calls).toHaveLength(0);
  });

  it('shows API errors and supports resetting edits', async () => {
    mockFetch(() => jsonResponse({ detail: 'Invalid story payload' }, 422));
    const { getByLabelText, getByRole, findByRole } = render(StoryOverview, {
      props: { story: story() }
    });

    await fireEvent.input(getByLabelText('Title'), { target: { value: 'Changed title' } });
    await fireEvent.click(getByRole('button', { name: 'Save changes' }));
    expect(await findByRole('alert')).toHaveTextContent('Invalid story payload');

    await fireEvent.click(getByRole('button', { name: 'Reset' }));
    expect(getByLabelText('Title')).toHaveValue('Momo ad');
  });
});
