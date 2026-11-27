// Synthetic fixture call. Invented text, no real recording, no personal data.

const L = (speaker, text, tag = null) => ({ speaker, text, tag });

export const LINES = [
  L('S1', 'Thanks for making time today. I would like to go through the supply terms for next year.'),
  L('S2', 'Of course. We value this account and want to find a good arrangement.'),
  L('S1', 'Can you confirm the delivery date for the first batch?'),
  L('S2', 'We are fully on track for the March delivery.', 'f1'),
  L('S1', 'Great, I will tell the team.'),
  L('S2', 'Please do. Our plant has had a steady quarter.', 'r1'),
  L('S1', 'Now to price. Last year it was fourteen per unit.'),
  L('S2', 'We know. Raw material costs moved, so we need to talk about that.'),
  L('S1', 'What number are you thinking of?'),
  L('S2', 'The price is the best we can offer.', 'f2'),
  L('S1', 'That is higher than I expected. Is there room?'),
  L('S2', 'A little, if you commit to a larger volume.', 'r2'),
  L('S1', 'How large?'),
  L('S2', 'Around twenty percent more than this year.'),
  L('S1', 'Are other customers asking for the same capacity?'),
  L('S2', 'There are no other buyers waiting.', 'f3'),
  L('S1', 'Understood. That helps me plan.'),
  L('S2', 'We would still need a decision by the end of the month.', 'r3'),
  L('S1', 'Who else has to approve on your side?'),
  L('S2', 'Our team has signed off on this.', 'f4'),
  L('S1', 'Good. And the payment terms?'),
  L('S2', 'Thirty days from invoice, as before.', 'r4'),
  L('S1', 'Can you keep the thirty days if the volume goes up?'),
  L('S2', 'Yes, that fits our budget.', 'f5'),
  L('S1', 'Then let me take this back and come back to you on Friday.'),
  L('S2', 'That works. I will send the draft terms tomorrow.', 'r5'),
];

const STEP = 12;
export const DURATION_S = LINES.length * STEP;

export function buildTranscript() {
  return LINES.map((l, i) => ({
    index: i,
    speaker: l.speaker,
    start_s: i * STEP,
    end_s: i * STEP + STEP - 1,
    text: l.text,
    tag: l.tag,
  }));
}

const FLAGGED = {
  f1: {
    channels: ['voice', 'face'],
    confidence: 'high',
    cues: ['Pitch rose and speech slowed on "fully"', 'Gaze moved away from the camera for two seconds'],
    said: 'Delivery is on track for March.',
    showed: 'Voice pitch and gaze changed while this was said.',
  },
  f2: {
    channels: ['face'],
    confidence: 'medium',
    cues: ['Brief lip press before the sentence'],
    said: 'This is the best price available.',
    showed: 'A short facial movement came just before the price.',
  },
  f3: {
    channels: ['voice', 'body'],
    confidence: 'low',
    cues: ['Speech rate dropped', 'Shoulders shifted twice'],
    said: 'No other buyers are waiting.',
    showed: 'Speech rate and posture changed during the sentence.',
  },
  f4: {
    channels: ['body'],
    confidence: 'medium',
    cues: ['Hand moved to the face'],
    said: 'The team has approved this.',
    showed: 'A hand-to-face movement appeared as the sentence started.',
  },
  f5: {
    channels: ['voice'],
    confidence: 'high',
    cues: ['A longer pause before "Yes"', 'Pitch dipped at the end'],
    said: 'The terms fit the budget.',
    showed: 'A pause and a pitch dip surrounded the answer.',
  },
};

/** Moment definitions, one per tagged line. Ids get the call id prefixed by the server. */
export function buildMoments() {
  const tr = buildTranscript();
  return tr
    .filter((l) => l.tag)
    .map((l, k) => {
      const prev = tr[l.index - 1];
      const next = tr[l.index + 1];
      return {
        key: l.tag,
        flagged: l.tag.startsWith('f'),
        start_s: l.start_s,
        end_s: l.end_s,
        quote: l.text,
        before: prev ? { speaker: prev.speaker, text: prev.text } : null,
        after: next ? { speaker: next.speaker, text: next.text } : null,
        hasClip: k !== 2,
        detail: FLAGGED[l.tag] ?? null,
        lineIndex: l.index,
      };
    });
}

export function buildTimeline() {
  const pts = [];
  for (let t = 0; t <= DURATION_S; t += 12) pts.push(t);
  return {
    duration_s: DURATION_S,
    text_sentiment: pts.map((t, i) => ({ t, v: Number((0.2 + 0.5 * Math.sin(i / 3)).toFixed(3)) })),
    nonverbal: pts.map((t, i) => ({ t, v: Number((0.4 + 0.3 * Math.sin(i / 2 + 1) + (i % 5 === 3 ? 0.25 : 0)).toFixed(3)) })),
  };
}

export const TOPICS = [
  { topic: 'Delivery date', label: 'Mixed' },
  { topic: 'Price', label: 'Negative' },
  { topic: 'Volume', label: 'Positive' },
  { topic: 'Payment terms', label: 'Positive' },
];

export const SUMMARY =
  'The call was cooperative in wording. Five moments are worth a second look, mostly around delivery and price.';
export const POINT_TO_CHECK = { text: 'Ask for the March delivery date in writing and compare it with the plant schedule.', at_s: 36 };
export const NEXT_QUESTIONS = [
  'Can you send the production schedule for the first batch?',
  'What changed in the raw material cost since last year?',
  'Who signs off on the final terms, and when?',
];
export const CAVEATS = [
  'These are signals, not verdicts. Check each one against what you know.',
  'Lighting in the first minutes was low, which weakens facial signals.',
];
