import { describe, expect, it } from 'vitest';
import { seriesPoints } from '@/components/debrief/Timeline';
import { Highlight } from '@/components/debrief/Transcript';
import { mmss } from '@/lib/format';

describe('timeline helpers', () => {
  it('scales a series to its own range inside the plot area', () => {
    const pts = seriesPoints([{ t: 0, v: 0 }, { t: 50, v: 5 }, { t: 100, v: 10 }], 100).split(' ');
    expect(pts).toHaveLength(3);
    const ys = pts.map((p) => Number(p.split(',')[1]));
    expect(ys[0]).toBeGreaterThan(ys[1]);
    expect(ys[1]).toBeGreaterThan(ys[2]);
  });
  it('returns nothing for an empty series', () => {
    expect(seriesPoints([], 100)).toBe('');
  });
  it('formats times', () => {
    expect(mmss(65)).toBe('1:05');
    expect(mmss(0)).toBe('0:00');
  });
  it('exports the highlighter', () => {
    expect(typeof Highlight).toBe('function');
  });
});
