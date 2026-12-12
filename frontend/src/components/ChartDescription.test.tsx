import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import ChartDescription from './ChartDescription';

function renderDescription() {
  const onClose = vi.fn();
  render(<ChartDescription title="BTC trend" description="Upward momentum." onClose={onClose} />);
  return onClose;
}

describe('ChartDescription', () => {
  it('renders the title and description as a dialog', () => {
    renderDescription();

    expect(screen.getByRole('dialog')).toHaveAttribute('aria-modal', 'true');
    expect(screen.getByText('BTC trend')).toBeInTheDocument();
    expect(screen.getByText('Upward momentum.')).toBeInTheDocument();
  });

  it('closes from the button', () => {
    const onClose = renderDescription();

    fireEvent.click(screen.getByRole('button', { name: 'Close description' }));

    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('closes on Escape', () => {
    const onClose = renderDescription();

    fireEvent.keyDown(document, { key: 'Escape' });

    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('closes on a backdrop press but not an inside press', () => {
    const onClose = renderDescription();
    const dialog = screen.getByRole('dialog');

    fireEvent.mouseDown(dialog);
    expect(onClose).not.toHaveBeenCalled();

    fireEvent.mouseDown(dialog.parentElement!);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('stops listening after unmount', () => {
    const onClose = vi.fn();
    const { unmount } = render(
      <ChartDescription title="t" description="d" onClose={onClose} />,
    );

    unmount();
    fireEvent.keyDown(document, { key: 'Escape' });

    expect(onClose).not.toHaveBeenCalled();
  });
});
