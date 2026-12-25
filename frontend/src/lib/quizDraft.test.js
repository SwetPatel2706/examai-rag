import { describe, it, expect } from 'vitest';
import { prepareQuestions } from './quizDraft';

const q = (over) => ({ stem: 'What is 2 + 2?', options: ['3', '4', '', ''], correct: 1, topicTag: ' Sums ', difficulty: 'easy', ...over });

describe('prepareQuestions', () => {
  it('drops unused option boxes and keeps pointing at the same answer', () => {
    const { questions, error } = prepareQuestions([q({ options: ['', '3', '', '4'], correct: 3 })]);
    expect(error).toBeNull();
    expect(questions[0]).toMatchObject({ options: ['3', '4'], correct: 1, topicTag: 'Sums', difficulty: 'easy' });
  });

  it('ignores untouched questions but not half-written ones', () => {
    const blank = q({ stem: '', options: ['', '', '', ''], correct: 0 });
    expect(prepareQuestions([q(), blank]).questions).toHaveLength(1);
    expect(prepareQuestions([q(), q({ stem: '' })]).error).toMatch(/^Question 2: .*question text/);
    expect(prepareQuestions([blank]).error).toBe('Add at least one question.');
  });

  it.each([
    [{ correct: 2 }, /correct answer/],
    [{ correct: -1 }, /correct answer/],
    [{ options: ['', '4', '', ''] }, /at least 2 options/],
    [{ options: ['4', '4', '', ''] }, /must be different/],
  ])('explains an invalid question %#', (over, message) => {
    expect(prepareQuestions([q(over)]).error).toMatch(message);
  });
});
