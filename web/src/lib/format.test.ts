import { describe, expect, it } from 'vitest';
import { estimateDuration, formatBytes, formatDuration, wordCount } from './format';

describe('format helpers', () => {
  it('formats byte sizes', () => {
    expect(formatBytes(0)).toBe('0 B');
    expect(formatBytes(900)).toBe('900 B');
    expect(formatBytes(1024)).toBe('1.00 KB');
    expect(formatBytes(1536)).toBe('1.50 KB');
    expect(formatBytes(10 * 1024 * 1024)).toBe('10.0 MB');
    expect(formatBytes(-10)).toBe('0 B');
  });

  it('counts words and estimates duration at 2.5 words per second', () => {
    expect(wordCount('')).toBe(0);
    expect(wordCount('   ')).toBe(0);
    expect(wordCount('one two\nthree')).toBe(3);
    expect(estimateDuration(5)).toBe(2);
    expect(estimateDuration(9)).toBe(3.6);
    expect(estimateDuration(-2)).toBe(0);
  });

  it('formats durations', () => {
    expect(formatDuration(0)).toBe('0.0s');
    expect(formatDuration(8.8)).toBe('8.8s');
    expect(formatDuration(61)).toBe('1m 1s');
    expect(formatDuration(125)).toBe('2m 5s');
  });
});
