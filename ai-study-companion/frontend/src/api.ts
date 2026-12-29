import type {
  BacklogItem, ChatResponse, DashboardData, Flashcard, GraphData, GraphRebuildResult, IngestJob,
  LessonPayload, LibraryFile, QuestionPublic, ReportData, SourceData, StudyPlan, SubjectSummary,
  SubmitOut, TeachBackFollowUpOut, TeachBackOut, TeachMePlan, VisionSteps,
} from './types'

export const DEMO_STUDENT_ID = 's_demo'

const API_BASE: string =
  (import.meta.env.VITE_API_BASE as string | undefined) ??
  (import.meta.env.DEV ? 'http://127.0.0.1:8000' : '')

export class ApiError extends Error {
  status: number
  detail: string
  constructor(status: number, detail: string) {
    super(detail)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

export function assetUrl(path?: string | null): string {
  if (!path) return ''
  if (/^https?:\/\//i.test(path)) return path
  return `${API_BASE}${path}`
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const isForm = init.body instanceof FormData
  const headers = new Headers(init.headers || {})
  if (!isForm && init.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json')
  let resp: Response
  try {
    resp = await fetch(`${API_BASE}${path}`, { ...init, headers })
  } catch {
    throw new ApiError(0, 'Cannot reach the Study Companion server. Is the backend running?')
  }
  if (!resp.ok) {
    let detail = `Request failed (${resp.status})`
    try {
      const body = await resp.json()
      if (typeof body?.detail === 'string') detail = body.detail
      else if (Array.isArray(body?.detail)) detail = body.detail.map((d: { msg?: string }) => d.msg || 'Invalid input').join('; ')
    } catch { /* keep default */ }
    throw new ApiError(resp.status, detail)
  }
  if (resp.status === 204) return undefined as T
  return await resp.json() as T
}

export const api = {
  getDashboard: (studentId = DEMO_STUDENT_ID) => request<DashboardData>(`/dashboard/${studentId}`),
  getSubjects: (studentId = DEMO_STUDENT_ID) => request<SubjectSummary[]>(`/subjects?student_id=${studentId}`),
  getPlan: (studentId = DEMO_STUDENT_ID) => request<StudyPlan>(`/plan/${studentId}`),
  getBacklog: (studentId = DEMO_STUDENT_ID) => request<BacklogItem[]>(`/backlog/${studentId}`),
  resolveBacklog: (itemId: number, studentId = DEMO_STUDENT_ID) =>
    request<BacklogItem>(`/backlog/${studentId}/${itemId}/resolve`, { method: 'POST' }),
  getStreak: (studentId = DEMO_STUDENT_ID) => request<DashboardData['streak']>(`/streak/${studentId}`),

  updateStudent: (studentId: string, payload: { name?: string; daily_minutes?: number; exam_date?: string }) =>
    request<{ student_id?: string; id?: string; name?: string; daily_minutes?: number }>(
      `/students/${encodeURIComponent(studentId)}`,
      { method: 'PATCH', body: JSON.stringify(payload) },
    ),
  addSubject: (payload: { subject_id?: string; name?: string; exam_date?: string; priority?: number; daily_minutes?: number }, studentId = DEMO_STUDENT_ID) =>
    request<SubjectSummary[]>(`/students/${studentId}/subjects`, { method: 'POST', body: JSON.stringify(payload) }),
  updateSubjectStatus: (subjectId: string, status: 'active' | 'completed', studentId = DEMO_STUDENT_ID) =>
    request<SubjectSummary[]>(`/students/${studentId}/subjects/${encodeURIComponent(subjectId)}`, { method: 'PATCH', body: JSON.stringify({ status }) }),
  renameSubject: (subjectId: string, name: string, studentId = DEMO_STUDENT_ID) =>
    request<SubjectSummary[]>(`/students/${studentId}/subjects/${encodeURIComponent(subjectId)}`, { method: 'PATCH', body: JSON.stringify({ name }) }),
  rebuildGraph: (subjectId: string) =>
    request<GraphRebuildResult>(`/subjects/${encodeURIComponent(subjectId)}/rebuild-graph`, { method: 'POST' }),
  removeSubject: (subjectId: string, studentId = DEMO_STUDENT_ID, deleteResources = false) =>
    request<SubjectSummary[]>(
      `/students/${studentId}/subjects/${encodeURIComponent(subjectId)}${deleteResources ? '?delete_resources=true' : ''}`,
      { method: 'DELETE' },
    ),
  getFlashcards: (subjectId?: string | null, n = 10, studentId = DEMO_STUDENT_ID, refresh = false) => {
    const params = new URLSearchParams({ n: String(n) })
    if (subjectId) params.set('subject_id', subjectId)
    if (refresh) params.set('refresh', 'true')
    return request<Flashcard[]>(`/learner/${encodeURIComponent(studentId)}/flashcards?${params.toString()}`)
  },
  ingestResource: (file: File, subjectId?: string | null) => {
    const form = new FormData()
    form.append('file', file)
    if (subjectId) form.append('subject_id', subjectId)
    return request<IngestJob>('/ingest', { method: 'POST', body: form })
  },
  getIngestJob: (jobId: string) => request<IngestJob>(`/ingest/${encodeURIComponent(jobId)}`),
  getLibrary: () => request<LibraryFile[]>('/library'),
  deleteResource: (subjectId: string, filename: string) =>
    request<{ subject_id: string; filename: string; deleted_chunks: number; deleted_concepts: number }>(
      `/library/${encodeURIComponent(subjectId)}/${encodeURIComponent(filename)}`,
      { method: 'DELETE' },
    ),

  chat: (payload: {
    student_id: string
    question: string
    subject_id?: string | null
    history?: { role: 'user' | 'assistant'; content: string }[]
  }) => request<ChatResponse>('/chat', { method: 'POST', body: JSON.stringify(payload) }),

  getLesson: (conceptId: string, studentId = DEMO_STUDENT_ID, detailed = false) =>
    request<LessonPayload>(
      `/lesson/${encodeURIComponent(studentId)}/${encodeURIComponent(conceptId)}${detailed ? '?detailed=true' : ''}`,
    ),
  getGraph: (subjectId?: string | null, studentId = DEMO_STUDENT_ID) => {
    const params = new URLSearchParams({ student_id: studentId })
    if (subjectId) params.set('subject_id', subjectId)
    return request<GraphData>(`/graph?${params.toString()}`)
  },
  getSource: (chunkId: string) => request<SourceData>(`/source/${encodeURIComponent(chunkId)}`),

  createTeachMePlan: (studentId: string, subjectIds: string[], conceptIds: string[] = [], includePrerequisites = true) =>
    request<TeachMePlan>('/teach-me/plan', {
      method: 'POST',
      body: JSON.stringify({
        student_id: studentId, subject_ids: subjectIds, concept_ids: conceptIds,
        include_prerequisites: includePrerequisites,
      }),
    }),
  getTeachMePlan: (planId: string, studentId: string) =>
    request<TeachMePlan>(`/teach-me/${encodeURIComponent(planId)}?student_id=${encodeURIComponent(studentId)}`),
  completeTeachStep: (planId: string, stepId: number, studentId: string) =>
    request<TeachMePlan>(`/teach-me/${encodeURIComponent(planId)}/step/${encodeURIComponent(String(stepId))}/complete?student_id=${encodeURIComponent(studentId)}`, { method: 'POST' }),
  skipTeachStep: (planId: string, stepId: number, studentId: string) =>
    request<TeachMePlan>(`/teach-me/${encodeURIComponent(planId)}/step/${encodeURIComponent(String(stepId))}/skip?student_id=${encodeURIComponent(studentId)}`, { method: 'POST' }),

  evaluateTeachBack: (studentId: string, conceptId: string, explanation: string, inputMode = 'text') =>
    request<TeachBackOut>('/teach-back/evaluate', {
      method: 'POST',
      body: JSON.stringify({ student_id: studentId, concept_id: conceptId, explanation, input_mode: inputMode }),
    }),
  submitTeachBackFollowUp: (sessionId: string, answer: string) =>
    request<TeachBackFollowUpOut>(`/teach-back/${encodeURIComponent(sessionId)}/follow-up`, {
      method: 'POST', body: JSON.stringify({ answer }),
    }),

  createQuiz: (payload: {
    student_id: string
    subject_id?: string | null
    scope?: { topics?: string[]; concepts?: string[] }
    n_questions?: number
    types?: QuestionPublic['type'][]
    mode?: 'practice' | 'exam' | 'diagnostic' | 'weakness'
    difficulty?: 'adaptive' | 'easy' | 'medium' | 'hard'
  }) => request<{ quiz_id: string; mode: string; questions: QuestionPublic[] }>('/quiz', {
    method: 'POST', body: JSON.stringify(payload),
  }),
  submitQuiz: (quizId: string, answers: { question_id: string; answer: string; time_taken_s?: number }[]) =>
    request<SubmitOut>(`/quiz/${encodeURIComponent(quizId)}/submit`, {
      method: 'POST', body: JSON.stringify({ answers }),
    }),
  getReport: (quizId: string) => request<ReportData>(`/quiz/${encodeURIComponent(quizId)}/report`),

  visionChat: (file: File, studentId: string, question: string) => {
    const form = new FormData()
    form.append('file', file)
    form.append('student_id', studentId)
    form.append('question', question)
    return request<{ answer: string; image_url: string; mode: string }>('/vision/chat', { method: 'POST', body: form })
  },
  reviewNumericalSteps: (quizId: string, questionId: string, file: File, studentId: string) => {
    const form = new FormData()
    form.append('file', file)
    form.append('student_id', studentId)
    return request<VisionSteps>(`/quiz/${encodeURIComponent(quizId)}/questions/${encodeURIComponent(questionId)}/steps`, { method: 'POST', body: form })
  },
  speak: async (payload: { text: string; voice: string; rate: string }, signal?: AbortSignal): Promise<Blob> => {
    let resp: Response
    try {
      resp = await fetch(`${API_BASE}/voice/speak`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
        signal,
      })
    } catch (err) {
      if ((err as { name?: string })?.name === 'AbortError') throw err
      throw new ApiError(0, 'Cannot reach the Study Companion server. Is the backend running?')
    }
    if (!resp.ok) {
      let detail = `Speech request failed (${resp.status})`
      try {
        const body = await resp.json()
        if (typeof body?.detail === 'string') detail = body.detail
      } catch { /* keep default */ }
      throw new ApiError(resp.status, detail)
    }
    const blob = await resp.blob()
    if (!blob.size) throw new ApiError(502, 'Speech response was empty.')
    return blob
  },
}
