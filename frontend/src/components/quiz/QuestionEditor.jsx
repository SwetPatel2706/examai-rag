import React from 'react';
import { cn } from '@/lib/utils';

/** One question of the quiz form: text, options, correct answer, topic, difficulty. */
export default function QuestionEditor({ question, index, onChange, onDelete }) {
  return (
    <div className="bg-white rounded-2xl border border-outline-variant p-sp-md space-y-3">
      <div className="flex items-center justify-between">
        <span className="font-label-sm text-label-sm text-secondary uppercase tracking-wider">Question {index + 1}</span>
        <button
          type="button"
          onClick={onDelete}
          aria-label={`Delete question ${index + 1}`}
          className="p-sp-xs rounded-lg hover:bg-error-container text-outline hover:text-error transition-colors"
        >
          <span aria-hidden="true" className="material-symbols-outlined text-[18px]">delete</span>
        </button>
      </div>

      {/* Question stem */}
      <textarea
        className="w-full resize-none border border-outline-variant rounded-xl px-3 py-2 font-body-md text-body-md outline-none focus:border-primary transition-colors min-h-[60px]"
        placeholder="Enter question…"
        aria-label={`Question ${index + 1} text`}
        value={question.stem}
        onChange={(e) => onChange({ ...question, stem: e.target.value })}
        rows={2}
      />

      {/* Options */}
      <div className="space-y-2">
        {question.options.map((opt, oi) => (
          <div key={oi} className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => onChange({ ...question, correct: oi })}
              aria-pressed={question.correct === oi}
              aria-label={`Mark option ${String.fromCharCode(65 + oi)} of question ${index + 1} as correct`}
              className={cn(
                'w-5 h-5 rounded-full border-2 flex items-center justify-center shrink-0 transition-all',
                question.correct === oi ? 'border-primary bg-primary' : 'border-outline-variant hover:border-primary/60'
              )}
            >
              {question.correct === oi && (
                <span aria-hidden="true" className="material-symbols-outlined text-on-primary text-[12px]">check</span>
              )}
            </button>
            <input
              type="text"
              className="flex-1 border border-outline-variant rounded-lg px-3 py-1.5 font-label-md text-label-md outline-none focus:border-primary transition-colors"
              placeholder={`Option ${String.fromCharCode(65 + oi)}`}
              aria-label={`Question ${index + 1} option ${String.fromCharCode(65 + oi)}`}
              value={opt}
              onChange={(e) => {
                const opts = [...question.options];
                opts[oi] = e.target.value;
                onChange({ ...question, options: opts });
              }}
            />
          </div>
        ))}
      </div>

      {/* Weak-topic reports group by this tag; untagged questions are left out. */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <input
          type="text"
          maxLength={200}
          className="border border-outline-variant rounded-lg px-3 py-1.5 font-label-md text-label-md outline-none focus:border-primary transition-colors"
          placeholder="Topic, for weak-topic reports"
          aria-label={`Question ${index + 1} topic`}
          value={question.topicTag ?? ''}
          onChange={(e) => onChange({ ...question, topicTag: e.target.value })}
        />
        <select
          className="border border-outline-variant rounded-lg px-3 py-1.5 font-label-md text-label-md outline-none focus:border-primary transition-colors bg-white"
          aria-label={`Question ${index + 1} difficulty`}
          value={question.difficulty ?? 'medium'}
          onChange={(e) => onChange({ ...question, difficulty: e.target.value })}
        >
          <option value="easy">Easy</option>
          <option value="medium">Medium</option>
          <option value="hard">Hard</option>
        </select>
      </div>
    </div>
  );
}
