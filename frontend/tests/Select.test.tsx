import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import Select from '../components/Select';

describe('Select', () => {
  it('is a native select with its own, hidden-from-screen-readers chevron (#77)', async () => {
    const onChange = vi.fn();
    const { container } = render(
      <>
        <label htmlFor="sort">Sort</label>
        <Select id="sort" defaultValue="date_desc" onChange={onChange}>
          <option value="date_desc">Newest first</option>
          <option value="date_asc">Oldest first</option>
        </Select>
      </>,
    );

    const select = screen.getByLabelText('Sort');
    expect(select.tagName).toBe('SELECT');
    // The browser's arrow is hidden, and the right padding leaves room for the drawn one.
    expect(select).toHaveClass('appearance-none', 'pr-8');
    expect(container.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');

    await userEvent.selectOptions(select, 'Oldest first');
    expect(select).toHaveValue('date_asc');
    expect(onChange).toHaveBeenCalledTimes(1);
  });
});
