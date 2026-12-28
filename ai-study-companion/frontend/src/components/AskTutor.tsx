import { useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowUp, CheckCircle2, ImagePlus, Lightbulb, MessageCircle, Send, Trash2, X, XCircle,
} from 'lucide-react'
import { api } from '../api'
import type {
  ChatMessage, Citation, QuestionPublic, SubjectSummary, SubmitOut,
} from '../types'
import { uid } from '../lib/format'
import { CitationList } from './Bits'
import { MathText } from './MathText'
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

const SUGGESTION_TEMPLATES: ((name: string) => string)[] = [
  (name) => `Explain ${name} in simple words.`,
  (name) => `Give me an example of ${name}.`,
  (name) => `What is the most common mistake with ${name}?`,
]

const FALLBACK_SUGGESTIONS = [
  'Explain the main idea of this topic in simple words.',
  'What is the most common mistake in this topic?',
]

function buildSuggestions(names: string[]): string[] {
  const unique: string[] = []
  const seen = new Set<string>()
  names.forEach((raw) => {
    const name = raw.trim()
    const key = name.toLowerCase()
    if (!name || seen.has(key)) return
    seen.add(key)
    unique.push(name)
  })
  if (unique.length === 0) return []
  return SUGGESTION_TEMPLATES.map((template, i) => template(unique[i % unique.length]))
}

interface CheckCardProps {
  question: QuestionPublic
  quizId: string
  onOpenSource: (citation: Citation) => void
  onRefresh: () => void | Promise<void>
  notify: (message: string) => void
}

function CheckQuestionCard({ question, quizId, onOpenSource, onRefresh, notify }: CheckCardProps) {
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
      notify('Add an answer first.')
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
        <span className="kicker"><Lightbulb size={14} /> Quick check</span>
        <span className="muted small">Optional. Your answer updates progress for this concept.</span>
      </div>
      <p className="check-question"><MathText text={question.question} /></p>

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
              <span><MathText text={opt.text} /></span>
            </button>
          ))}
        </div>
      )}
      {!result && question.type === 'short' && (
        <ShortAnswerField
          value={answer}
          onChange={setAnswer}
          onTranscript={(t) => setAnswer((v) => `${v}${v ? ' ' : ''}${t}`)}
          onSubmit={() => void submit()}
          disabled={busy}
          placeholder="Answer in a sentence or two…"
        />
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
        const full = fb.score >= 0.999
        const partial = !full && fb.score > 0
        return (
          <div className={`check-result ${full ? 'is-correct' : 'is-wrong'}`}>
            <div className="check-result-title">
              {full ? <CheckCircle2 size={18} /> : <XCircle size={18} />}
              <strong>{full ? 'Correct' : partial ? 'Partially correct' : 'Incorrect'}</strong>
              {!full && (
                <span className="correct-answer">
                  Answer: <MathText text={displayCorrectAnswer(fb.correct_answer, question)} />
                </span>
              )}
            </div>
            {fb.misconception && <p className="misconception"><MathText text={fb.misconception} /></p>}
            {fb.explanation && <p><MathText text={fb.explanation} /></p>}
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
        return <MathText key={idx} text={part} />
      })}
    </div>
  )
}

export function AskTutor({ studentId, subjects, initialSubjectId, onOpenSource, onRefresh, notify }: AskTutorProps) {
  const enrolled = subjects.filter((s) => s.enrolled && (s.status ?? 'active') === 'active')
  const defaultSubject = initialSubjectId || enrolled[0]?.subject_id || null
  const [subjectId, setSubjectId] = useState<string | null>(defaultSubject)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [imageFile, setImageFile] = useState<File | null>(null)
  const [imagePreview, setImagePreview] = useState<string | null>(null)
  const [imageError, setImageError] = useState<string | null>(null)
  const [conceptSuggestions, setConceptSuggestions] = useState<string[]>([])
  const messagesEndRef = useRef<HTMLDivElement>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const objectUrlsRef = useRef<Set<string>>(new Set())

  const revokeObjectUrl = (url: string | null | undefined) => {
    if (!url || !objectUrlsRef.current.has(url)) return
    URL.revokeObjectURL(url)
    objectUrlsRef.current.delete(url)
  }

  useEffect(() => {
    if (initialSubjectId) setSubjectId(initialSubjectId)
  }, [initialSubjectId])

  useEffect(() => {
    // If the selected subject is removed, completed, or otherwise no longer active, reset the scope.
    if (subjectId !== null && !enrolled.some((s) => s.subject_id === subjectId)) {
      setSubjectId(enrolled[0]?.subject_id ?? null)
    }
  }, [enrolled, subjectId])

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages, busy])

  useEffect(() => () => {
    objectUrlsRef.current.forEach((url) => URL.revokeObjectURL(url))
    objectUrlsRef.current.clear()
  }, [])

  const subject = useMemo(() => enrolled.find((s) => s.subject_id === subjectId) || null, [enrolled, subjectId])

  useEffect(() => {
    if (!subjectId) {
      setConceptSuggestions([])
      return
    }
    let alive = true
    setConceptSuggestions([])
    api.getGraph(subjectId, studentId)
      .then((graph) => {
        if (!alive) return
        const names = (graph.nodes || [])
          .slice()
          .sort((a, b) => (a.mastery ?? 0.3) - (b.mastery ?? 0.3))
          .map((node) => node.name)
        setConceptSuggestions(buildSuggestions(names))
      })
      .catch(() => { if (alive) setConceptSuggestions([]) })
    return () => { alive = false }
  }, [subjectId, studentId, subject?.n_concepts, subject?.n_chunks])

  const suggestions = conceptSuggestions.length > 0 ? conceptSuggestions : FALLBACK_SUGGESTIONS

  const pickImage = (file: File | null) => {
    if (!file) {
      revokeObjectUrl(imagePreview)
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
    revokeObjectUrl(imagePreview)
    const url = URL.createObjectURL(file)
    objectUrlsRef.current.add(url)
    setImageError(null)
    setImageFile(file)
    setImagePreview(url)
  }

  const clearChat = () => {
    if (busy) return
    objectUrlsRef.current.forEach((url) => URL.revokeObjectURL(url))
    objectUrlsRef.current.clear()
    setMessages([])
    setInput('')
    setImageFile(null)
    setImagePreview(null)
    setImageError(null)
    inputRef.current?.focus()
  }

  const send = async (textOverride?: string) => {
    // A suggestion click sends only the suggestion text, never a currently attached image.
    const useImage = !textOverride && !!imageFile
    const question = (textOverride ?? input).trim() || (useImage ? 'Explain what this image shows.' : '')
    if (!question || busy) return
    if (!textOverride) setInput('')
    const history = messages.filter((m) => !m.error && !m.pending).slice(-8).map((m) => ({
      role: m.role, content: m.content,
    }))
    const userMsg: ChatMessage = {
      id: uid('msg'), role: 'user', content: question,
      imageUrl: useImage ? imagePreview : undefined,
    }
    setMessages((prev) => [...prev, userMsg])
    const pendingId = uid('msg')
    setMessages((prev) => [...prev, { id: pendingId, role: 'assistant', content: '', pending: true }])
    setBusy(true)
    const file = useImage ? imageFile : null
    if (useImage) {
      // Keep preview URL alive for the user message; the composer preview is cleared.
      setImageFile(null)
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
        <button
          type="button"
          className="btn btn-quiet btn-sm clear-chat-button"
          onClick={clearChat}
          disabled={busy || (messages.length === 0 && !imageFile && !input.trim())}
          title="Clear this conversation and start a new one"
        >
          <Trash2 size={14} /> Clear chat
        </button>
      </div>

      <div className="chat-scroll">
        {messages.length === 0 && (
          <div className="chat-empty">
            <div className="chat-empty-mark"><MessageCircle size={22} /></div>
            <h3>Ask from your course material</h3>
            <p>
              Answers use your uploaded material and show where they come from. If the material doesn’t cover something, I’ll say so.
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
            {m.role === 'assistant' && <div className="avatar assistant-avatar"><MessageCircle size={15} /></div>}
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
                          {c.name}
                        </span>
                      ))}
                    </div>
                  )}
                  {m.citations && m.citations.length > 0 && (
                    <CitationList citations={m.citations} onOpenSource={onOpenSource} compact />
                  )}
                  {m.checkQuestion && m.checkQuizId && (
                    <CheckQuestionCard
                      question={m.checkQuestion} quizId={m.checkQuizId}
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
          Grounded in your course. {subject ? `Scope: ${subject.name}` : 'Scope: all active subjects'}
        </p>
      </div>
    </div>
  )
}
