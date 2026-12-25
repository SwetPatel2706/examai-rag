const MIN_QUESTION_LENGTH = 3;
const MIN_OPTIONS = 2;

/**
 * Turn the editor's questions into ones the API accepts, or explain what is
 * wrong. Untouched questions are dropped, and so are unused option boxes, which
 * makes two-option (true/false) questions possible. `correct` stays an index,
 * remapped to the remaining options.
 *
 * @returns {{ questions: object[], error: string | null }}
 */
export function prepareQuestions(questions) {
  const prepared = [];
  for (const [i, question] of questions.entries()) {
    const stem = question.stem.trim();
    const options = question.options.map((option) => option.trim());
    if (!stem && options.every((option) => !option)) continue;

    const fail = (message) => ({ questions: [], error: `Question ${i + 1}: ${message}` });
    if (stem.length < MIN_QUESTION_LENGTH) return fail(`enter at least ${MIN_QUESTION_LENGTH} characters of question text.`);
    if (!options[question.correct]) return fail('mark an option that has text as the correct answer.');

    const filled = options.filter(Boolean);
    if (filled.length < MIN_OPTIONS) return fail(`fill in at least ${MIN_OPTIONS} options.`);
    if (new Set(filled).size !== filled.length) return fail('every option must be different.');

    prepared.push({
      ...question,
      stem,
      options: filled,
      correct: filled.indexOf(options[question.correct]),
      topicTag: question.topicTag?.trim() || null,
    });
  }
  return { questions: prepared, error: prepared.length ? null : 'Add at least one question.' };
}
