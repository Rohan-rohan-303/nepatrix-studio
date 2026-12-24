import { describe, expect, it } from 'vitest';
import { render } from '@testing-library/svelte';
import ScriptDiff from './ScriptDiff.svelte';

describe('ScriptDiff', () => {
  it('shows helper text before a comparison and while loading', async () => {
    const { getByText, rerender } = render(ScriptDiff, {
      props: { diff: null, loading: false, error: '' }
    });
    expect(getByText(/Choose two versions/)).toBeInTheDocument();

    await rerender({ diff: null, loading: true, error: '' });
    expect(getByText('Loading diff…')).toBeInTheDocument();
  });

  it('shows errors and empty diffs', async () => {
    const { getByRole, getByText, rerender } = render(ScriptDiff, {
      props: { diff: null, loading: false, error: 'Script v9 not found' }
    });
    expect(getByRole('alert')).toHaveTextContent('Script v9 not found');

    await rerender({
      diff: { a: 'v1', b: 'v2', unified: '', lines: [] },
      loading: false,
      error: ''
    });
    expect(getByText('No differences between v1 and v2.')).toBeInTheDocument();
  });

  it('renders coloured diff lines with markers', () => {
    const { container } = render(ScriptDiff, {
      props: {
        diff: {
          a: 'v1',
          b: 'v2',
          unified: '--- a\\n+++ b',
          lines: [
            { kind: 'meta', text: '--- script.v1.json' },
            { kind: 'remove', text: 'Old' },
            { kind: 'add', text: 'New' },
            { kind: 'equal', text: 'Same' }
          ]
        }
      }
    });
    expect(container.querySelectorAll('[data-testid="diff-line"]')).toHaveLength(4);
    expect(container.querySelector('[data-kind="remove"]')).toHaveTextContent('Old');
    expect(container.querySelector('[data-kind="add"]')).toHaveTextContent('New');
    expect(container.querySelector('[data-kind="meta"]')).toHaveTextContent('--- script.v1.json');
  });
});
