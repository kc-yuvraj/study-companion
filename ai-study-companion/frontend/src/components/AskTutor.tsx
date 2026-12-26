import { useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowUp, CheckCircle2, ImagePlus, Lightbulb, MessageCircle, Send, Sparkles, X, XCircle,
} from 'lucide-react'
import { api } from '../api'
import type {
  ChatMessage, Citation, QuestionPublic, SubjectSummary, SubmitOut,
} from '../types'
import { shortDate, uid } from '../lib/format'
import { CitationList } from './Bits'
import { MicButton } from './MicButton'
import { NumericFields, ShortAnswerField, emptyNumeric, numericAnswerString, type NumericParts } from './AnswerInputs'

interface AskTutorProps {
  studentId: string
  subjects: SubjectSummary[]
  initialSubjectId?: string | null
  onOpenSource: (citation: Citation) => void
  onRefresh: () => void | Promise<void>
  notify: (message: string) => void
}

const SUGGESTIONS: Record<string, string[]> = {
  thermodynamics: [
    'Why can entropy decrease in a refrigerator?',
    'What is the Carnot efficiency limit?',
    'Explain Boltzmann entropy in simple words.',
  ],
  calculus: [
    'Why does the chain rule multiply by the inner derivative?',
    'What is the limit definition of a derivative?',
    'How do I find an absolute maximum on a closed interval?',
  ],
  default: [
    'Explain the main idea of the first page in simple words.',
    'What is the most common mistake in this topic?',
  ],
}

interface CheckCardProps {
  question: QuestionPublic
  quizId: string
  studentId: string
  onOpenSource: (citation: Citation) => void
  onRefresh: () => void | Promise<void>
  notify: (message: string) => void
}

function CheckQuestionCard({ question, quizId, studentId, onOpenSource, onRefresh, notify }: CheckCardProps) {
  const [answer, setAnswer] = useState('')
  const [parts, setParts] = useState<NumericParts>(emptyNumeric())
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<SubmitOut | null>(null)
  const startedAt = useRef(Date.now())

  const submit = async () => {
    const finalAnswer = question.type === 'numerical'
      ? numericAnswerString(parts)
      : answer.trim()
    if (!finalAnswer) {
      notify('Add an answer first — even “I’m not sure” is useful.')
      return
    }
    setBusy(true)
    try {
      const res = await api.submitQuiz(quizId, [{
        question_id: question.id, answer: finalAnswer,
        time_taken_s: Math.max(1, (Date.now() - startedAt.current) / 1000),
      }])
      setResult(res)
      await onRefresh()
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Could not submit the check question.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="check-card">
      <div className="check-card-head">
        <span className="eyebrow"><Lightbulb size={14} /> Quick check for understanding</span>
        <span className="muted small">Not a test — it helps tune your next step.</span>
      </div>
      <p className="check-question">{question.question}</p>

      {!result && question.type === 'mcq' && (
        <div className="option-list is-compact">
          {question.options?.map((opt) => (
            <button
              key={opt.id}
              className={`option-button ${answer === opt.id ? 'is-selected' : ''}`}
              onClick={() => setAnswer(opt.id)}
              disabled={busy}
            >
              <span className="option-letter">{opt.id}</span>
              <span>{opt.text}</span>
            </button>
          ))}
        </div>
      )}
      {!result && question.type === 'short' && (
        <ShortAnswerField value={answer} onChange={setAnswer} onTranscript={(t) => setAnswer((v) => `${v} ${t}`.trim())} disabled={busy} placeholder="Answer in a sentence or two…" />
      )}
      {!result && question.type === 'numerical' && (
        <NumericFields parts={parts} onChange={setParts} expectedUnit={question.unit} disabled={busy} />
      )}

      {!result && (
        <div className="check-card-actions">
          <button className="btn btn-primary btn-sm" onClick={submit} disabled={busy}>
            {busy ? 'Checking…' : 'Check my answer'} <Send size={14} />
          </button>
        </div>
      )}

      {result && result.feedback[0] && (() => {
        const fb = result.feedback[0]
        const change = result.mastery_changes[0]
        return (
          <div className={`check-result ${fb.correct ? 'is-correct' : 'is-wrong'}`}>
            <div className="check-result-title">
              {fb.correct ? <CheckCircle2 size={18} /> : <XCircle size={18} />}
              <strong>{fb.correct ? 'Nice — that’s correct.' : 'Not quite yet.'}</strong>
              {!fb.correct && <span className="correct-answer">Answer: {displayCorrectAnswer(fb.correct_answer, question)}</span>}
            </div>
            {fb.misconception && <p className="misconception">{fb.misconception}</p>}
            <p>{fb.explanation}</p>
            {change && (
              <div className="mini-mastery-change">
                <span>{change.name}</span>
                <strong>{Math.round(change.before * 100)}% → {Math.round(change.after * 100)}%</strong>
              </div>
            )}
            <CitationList citations={fb.citations} onOpenSource={onOpenSource} compact />
          </div>
        )
      })()}
    </div>
  )
}

function displayCorrectAnswer(answer: string, question: QuestionPublic): string {
  if (question.type === 'mcq') {
    const opt = question.options?.find((o) => o.id === answer)
    return opt ? `${opt.id}. ${opt.text}` : answer
  }
  return question.unit ? `${answer} ${question.unit}` : answer
}

function RichAnswer({ content, citations, onOpenSource }: {
  content: string
  citations?: Citation[]
  onOpenSource: (citation: Citation) => void
}) {
  const parts = content.split(/(\[\d+\])/g)
  return (
    <div className="rich-answer">
      {parts.map((part, idx) => {
        const match = /^\[(\d+)\]$/.exec(part)
        if (match && citations?.length) {
          const c = citations.find((x) => x.n === Number(match[1]))
          if (c) {
            return (
              <button key={idx} type="button" className="inline-cite" onClick={() => onOpenSource(c)} title={`Open source: ${c.source_title}`}>
                {match[1]}
              </button>
            )
          }
        }
        return <span key={idx}>{part}</span>
      })}
    </div>
  )
}

export function AskTutor({ studentId, subjects, initialSubjectId, onOpenSource, onRefresh, notify }: AskTutorProps) {
  const enrolled = subjects.filter((s) => s.enrolled)
  const defaultSubject = initialSubjectId || enrolled[0]?.subject_id || null
  const [subjectId, setSubjectId] = useState<string | null>(defaultSubject)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [imageFile, setImageFile] = useState<File | null>(null)
  const [imagePreview, setImagePreview] = useState<string | null>(null)
  const [imageError, setImageError] = useState<string | null>(null)
  const messagesEndRef = useRef<HTMLDivElement>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    if (initialSubjectId) setSubjectId(initialSubjectId)
  }, [initialSubjectId])

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages, busy])

  const subject = useMemo(() => enrolled.find((s) => s.subject_id === subjectId) || null, [enrolled, subjectId])
  const suggestions = SUGGESTIONS[subjectId || ''] || SUGGESTIONS.default

  const pickImage = (file: File | null) => {
    if (imagePreview) URL.revokeObjectURL(imagePreview)
    if (!file) {
      setImageFile(null); setImagePreview(null); setImageError(null)
      return
    }
    if (!['image/png', 'image/jpeg', 'image/jpg'].includes(file.type)) {
      setImageError('Use a PNG, JPG, or JPEG image.')
      return
    }
    if (file.size > 8 * 1024 * 1024) {
      setImageError('Image must be under 8 MB.')
      return
    }
    setImageError(null)
    setImageFile(file)
    setImagePreview(URL.createObjectURL(file))
  }

  const send = async (textOverride?: string) => {
    const question = (textOverride ?? input).trim() || (imageFile ? 'Explain what this image shows.' : '')
    if (!question || busy) return
    if (!textOverride) setInput('')
    const history = messages.filter((m) => !m.error && !m.pending).slice(-8).map((m) => ({
      role: m.role, content: m.content,
    }))
    const userMsg: ChatMessage = {
      id: uid('msg'), role: 'user', content: question, imageUrl: imagePreview,
    }
    setMessages((prev) => [...prev, userMsg])
    const pendingId = uid('msg')
    setMessages((prev) => [...prev, { id: pendingId, role: 'assistant', content: '', pending: true }])
    setBusy(true)
    const file = imageFile
    if (!textOverride) {
      setImageFile(null)
      // Keep preview URL alive for the user message; the composer preview is cleared.
      setImagePreview(null)
    }
    try {
      if (file) {
        const res = await api.visionChat(file, studentId, question)
        setMessages((prev) => prev.map((m) => m.id === pendingId ? {
          id: pendingId, role: 'assistant', content: res.answer, imageUrl: res.image_url,
        } : m))
      } else {
        const res = await api.chat({
          student_id: studentId, question, subject_id: subjectId, history,
        })
        setMessages((prev) => prev.map((m) => m.id === pendingId ? {
          id: pendingId,
          role: 'assistant',
          content: res.covered ? res.answer : (res.outside_note || res.answer),
          citations: res.citations,
          concepts: res.concepts,
          covered: res.covered,
          checkQuestion: res.check_question,
          checkQuizId: res.check_quiz_id,
          error: !res.covered,
        } : m))
        void onRefresh()
      }
    } catch (err) {
      const message = err instanceof Error ? err.message : 'The tutor could not answer right now.'
      setMessages((prev) => prev.map((m) => m.id === pendingId ? {
        id: pendingId, role: 'assistant', content: message, error: true,
      } : m))
    } finally {
      setBusy(false)
      inputRef.current?.focus()
    }
  }

  const onKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      void send()
    }
  }

  return (
    <div className="ask-tutor">
      <div className="scope-bar">
        <span className="scope-label">Asking from</span>
        <div className="chip-row">
          {enrolled.map((s) => (
            <button
              key={s.subject_id}
              className={`scope-chip ${subjectId === s.subject_id ? 'is-active' : ''}`}
              onClick={() => setSubjectId(s.subject_id)}
            >
              <span className="subject-dot" style={{ background: s.color }} /> {s.name}
            </button>
          ))}
          <button className={`scope-chip ${subjectId === null ? 'is-active' : ''}`} onClick={() => setSubjectId(null)}>
            All subjects
          </button>
        </div>
      </div>

      <div className="chat-scroll">
        {messages.length === 0 && (
          <div className="chat-empty">
            <div className="chat-empty-mark"><Sparkles size={25} /></div>
            <h3>Ask from your course, not the whole internet.</h3>
            <p>
              I’ll answer using your uploaded material and show exactly where it came from. When the material doesn’t cover something, I’ll say so.
            </p>
            <div className="suggestion-grid">
              {suggestions.map((s) => (
                <button key={s} className="suggestion-chip" onClick={() => void send(s)}>
                  <MessageCircle size={15} /> {s}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((m) => (
          <article key={m.id} className={`chat-row ${m.role} ${m.error ? 'is-error' : ''}`}>
            {m.role === 'assistant' && <div className="avatar assistant-avatar"><Sparkles size={16} /></div>}
            <div className="chat-bubble">
              {m.role === 'user' && m.imageUrl && (
                <img className="chat-upload-image" src={m.imageUrl} alt="Student upload" />
              )}
              {m.pending ? (
                <div className="typing-dots" aria-label="Tutor is thinking"><span /><span /><span /></div>
              ) : (
                <>
                  {m.role === 'assistant' && m.content !== '' ? (
                    <RichAnswer content={m.content} citations={m.citations} onOpenSource={onOpenSource} />
                  ) : (
                    <p>{m.content}</p>
                  )}
                  {m.role === 'assistant' && m.covered === false && (
                    <div className="not-covered-note">Not covered in your selected course material.</div>
                  )}
                  {m.concepts && m.concepts.length > 0 && (
                    <div className="concept-tags">
                      {m.concepts.map((c) => (
                        <span key={c.concept_id} className="concept-tag">
                          {c.name}{c.mastery != null ? ` · ${Math.round(c.mastery * 100)}%` : ''}
                        </span>
                      ))}
                    </div>
                  )}
                  {m.citations && m.citations.length > 0 && (
                    <CitationList citations={m.citations} onOpenSource={onOpenSource} compact />
                  )}
                  {m.checkQuestion && m.checkQuizId && (
                    <CheckQuestionCard
                      question={m.checkQuestion} quizId={m.checkQuizId} studentId={studentId}
                      onOpenSource={onOpenSource} onRefresh={onRefresh} notify={notify}
                    />
                  )}
                </>
              )}
            </div>
          </article>
        ))}
        <div ref={messagesEndRef} />
      </div>

      <div className="chat-composer-wrap">
        <div className="chat-composer">
          {imagePreview && (
            <div className="attachment-chip">
              <img src={imagePreview} alt="Selected upload" />
              <span>{imageFile?.name}</span>
              <button type="button" onClick={() => pickImage(null)} aria-label="Remove image"><X size={14} /></button>
            </div>
          )}
          <div className="composer-row">
            <button className="icon-button" onClick={() => fileRef.current?.click()} title="Upload PNG/JPG image" aria-label="Upload image" type="button">
              <ImagePlus size={19} />
            </button>
            <input
              ref={fileRef} type="file" accept=".png,.jpg,.jpeg,image/png,image/jpeg" hidden
              onChange={(e) => { pickImage(e.target.files?.[0] || null); e.target.value = '' }}
            />
            <MicButton
              disabled={busy}
              onTranscript={(t) => setInput((v) => `${v}${v ? ' ' : ''}${t}`)}
              onError={notify}
              label="Dictate your question"
            />
            <textarea
              ref={inputRef}
              className="chat-input"
              placeholder={subject ? `Ask ${subject.name} anything from your notes…` : 'Ask from any of your subjects…'}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={onKeyDown}
              rows={1}
              disabled={busy}
            />
            <button className="send-button" onClick={() => void send()} disabled={busy || (!input.trim() && !imageFile)} aria-label="Send question">
              <ArrowUp size={19} />
            </button>
          </div>
        </div>
        {imageError && <p className="field-error">{imageError}</p>}
        <p className="composer-hint">
          Grounded in your course. Voice and image inputs are optional. {subject ? `Scope: ${subject.name}` : 'Scope: all subjects'}
        </p>
      </div>
    </div>
  )
}
