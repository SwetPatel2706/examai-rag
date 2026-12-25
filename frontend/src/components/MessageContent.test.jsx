import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import MessageContent from './MessageContent';

const CITATIONS = [
  { num: 1, teacherName: 'Dr. Vance', materialFilename: 'Cells.pdf', sourceLocator: { type: 'page', value: 3 } },
  { num: 2, teacherName: 'Dr. Nair', materialFilename: 'ATP.pptx', sourceLocator: { type: 'slide', value: 7 } },
];

describe('MessageContent', () => {
  it('renders the markdown the model writes', () => {
    const { container } = render(
      <MessageContent text={'## Summary\nThe **mitochondria** makes `ATP`:\n\n- first *step*\n- second\n\n3. third\n\n```\na * b\n```'} />
    );
    expect(container.querySelector('strong')).toHaveTextContent('mitochondria');
    expect(container.querySelectorAll('ul li')).toHaveLength(2);
    expect(container.querySelector('ol')).toHaveAttribute('start', '3');
    expect(container.querySelector('em')).toHaveTextContent('step');
    expect(container.querySelector('pre')).toHaveTextContent('a * b');
    expect(container.textContent).not.toMatch(/\*\*|##|```/);
  });

  it('leaves arithmetic and unknown bracketed numbers alone', () => {
    render(<MessageContent text="2 * 3 * 4 and arr[5]" citations={CITATIONS} />);
    expect(screen.getByText('2 * 3 * 4 and arr[5]', { normalizer: (s) => s })).toBeInTheDocument();
  });

  it('never turns model output into markup', () => {
    const { container } = render(<MessageContent text={'<img src=x onerror=alert(1)> **ok**'} />);
    expect(container.querySelector('img')).toBeNull();
  });

  it('shows teacher, material and location for single and grouped markers', async () => {
    render(<MessageContent text="**Energy [1]** comes from ATP [1, 2]." citations={CITATIONS} />);
    expect(screen.getAllByRole('button', { name: 'Citation 1: Dr. Vance — Cells.pdf, Page 3' })).toHaveLength(2);
    await userEvent.hover(screen.getByRole('button', { name: /Citation 2/ }));
    expect(screen.getByText('Slide 7')).toBeInTheDocument();
  });
});
