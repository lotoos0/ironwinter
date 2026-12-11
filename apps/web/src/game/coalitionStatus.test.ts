import { describe, expect, it } from 'vitest';
import { coalitionStatus } from './coalitionStatus';

describe('coalition formation status', () => {
  it('distinguishes a destroyed army from living troops holding or withdrawing', () => {
    expect(coalitionStatus(20, 0, false)).toBe('battleUI.destroyed');
    expect(coalitionStatus(20, 0, true)).toBe('battleUI.destroyed');
    expect(coalitionStatus(20, 7, true)).toBe('battleUI.withdrawn');
    expect(coalitionStatus(20, 7, false)).toBe('battleUI.holding');
  });
  it('does not describe an initially empty garrison as destroyed', () => {
    expect(coalitionStatus(0, 0, false)).toBe('battleUI.emptyFormation');
    expect(coalitionStatus(0, 0, true)).toBe('battleUI.emptyFormation');
  });
});
