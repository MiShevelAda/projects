import { describe, expect, it, vi } from 'vitest';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MomentCard } from '@/components/debrief/MomentCard';
import { ApiError } from '@/lib/api';
import type { Moment } from '@/lib/types';
import { renderWithI18n } from './utils';

const plain: Moment = {
  id: 'm1',
  start_s: 42,
  end_s: 53,
  quote: 'We are fully on track.',
  before: { speaker: 'S1', text: 'Can you confirm?' },
  after: { speaker: 'S1', text: 'Great.' },
  clip_url: '/api/clips/m1',
  rating: null,
};

const flagged: Moment = {
  ...plain,
  channels: ['voice', 'face'],
  confidence: 'high',
  cues: ['Pitch rose'],
  said: 'On track.',
  showed: 'Voice changed.',
};

describe('MomentCard', () => {
  it('before reveal shows time, quote, context, clip and rating, but no cues or confidence', () => {
    renderWithI18n(<MomentCard moment={plain} index={0} revealed={false} evalMode onRate={vi.fn()} />);
    expect(screen.getByText('We are fully on track.')).toBeInTheDocument();
    expect(screen.getByText(/0:42/)).toBeInTheDocument();
    expect(screen.getByText(/Can you confirm/)).toBeInTheDocument();
    expect(screen.getByLabelText('Clip of this moment')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Yes' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'No' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Unsure' })).toBeInTheDocument();
    expect(screen.queryByTestId('moment-detail')).toBeNull();
    expect(screen.queryByText(/Face|Voice|Body/)).toBeNull();
    expect(screen.queryByText(/Confidence/)).toBeNull();
    expect(screen.queryByText(/Cues/)).toBeNull();
    expect(screen.queryByText('Random moment, for comparison')).toBeNull();
  });

  it('after reveal shows channels, confidence, said and showed, and cues', () => {
    renderWithI18n(<MomentCard moment={flagged} index={0} revealed evalMode onRate={vi.fn()} />);
    expect(screen.getByText('Face')).toBeInTheDocument();
    expect(screen.getByText('Voice')).toBeInTheDocument();
    expect(screen.getByRole('img', { name: /Confidence High, 3 of 3/ })).toBeInTheDocument();
    expect(screen.getByText('They said')).toBeInTheDocument();
    expect(screen.getByText('Voice changed.')).toBeInTheDocument();
    expect(screen.getByText('Pitch rose')).toBeInTheDocument();
  });

  it('labels a random moment after reveal', () => {
    renderWithI18n(<MomentCard moment={plain} index={0} revealed evalMode onRate={vi.fn()} />);
    expect(screen.getByText('Random moment, for comparison')).toBeInTheDocument();
    expect(screen.queryByTestId('moment-detail')).toBeNull();
  });

  it('does not label a moment as random when eval mode is off', () => {
    renderWithI18n(<MomentCard moment={flagged} index={0} revealed evalMode={false} onRate={vi.fn()} />);
    expect(screen.queryByText('Random moment, for comparison')).toBeNull();
  });

  it('sends the rating together with the comment', async () => {
    const user = userEvent.setup();
    const onRate = vi.fn().mockResolvedValue(undefined);
    renderWithI18n(<MomentCard moment={plain} index={0} revealed={false} evalMode onRate={onRate} />);
    await user.type(screen.getByLabelText(/Comment/), 'seemed rushed');
    await user.click(screen.getByRole('button', { name: 'Unsure' }));
    expect(onRate).toHaveBeenCalledWith('unsure', 'seemed rushed');
  });

  it('shows no player when there is no clip', () => {
    renderWithI18n(<MomentCard moment={{ ...plain, clip_url: null }} index={0} revealed={false} evalMode onRate={vi.fn()} />);
    expect(screen.queryByLabelText('Clip of this moment')).toBeNull();
  });
});

describe('MomentCard rating lock', () => {
  it('after reveal in eval mode the rating is read-only and shows the earlier answer', () => {
    renderWithI18n(<MomentCard moment={{ ...flagged, rating: 'no' }} index={0} revealed evalMode onRate={vi.fn()} />);
    for (const name of ['Yes', 'No', 'Unsure']) expect(screen.getByRole('button', { name })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'No' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByTestId('rating-locked')).toHaveTextContent('Your answer: No');
    expect(screen.getByTestId('rating-locked')).toHaveTextContent('final');
    expect(screen.queryByLabelText(/Comment/)).toBeNull();
  });

  it('stays open after reveal when eval mode is off', () => {
    renderWithI18n(<MomentCard moment={{ ...flagged, rating: 'no' }} index={0} revealed evalMode={false} onRate={vi.fn()} />);
    expect(screen.getByRole('button', { name: 'Yes' })).toBeEnabled();
    expect(screen.queryByTestId('rating-locked')).toBeNull();
  });

  it('a 409 already_revealed locks the card and shows no error', async () => {
    const user = userEvent.setup();
    const onRate = vi.fn().mockRejectedValue(new ApiError(409, 'already_revealed'));
    renderWithI18n(<MomentCard moment={plain} index={0} revealed={false} evalMode onRate={onRate} />);
    await user.click(screen.getByRole('button', { name: 'Yes' }));
    expect(onRate).toHaveBeenCalledTimes(1);
    expect(await screen.findByTestId('rating-locked')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.getByRole('button', { name: 'Yes' })).toBeDisabled();
  });

  it('any other failure still shows the error', async () => {
    const user = userEvent.setup();
    const onRate = vi.fn().mockRejectedValue(new ApiError(500, 'server_error'));
    renderWithI18n(<MomentCard moment={plain} index={0} revealed={false} evalMode onRate={onRate} />);
    await user.click(screen.getByRole('button', { name: 'Yes' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('could not save your rating');
  });
});
