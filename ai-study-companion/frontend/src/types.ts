export type ViewName = 'today' | 'tutor' | 'practice'

export interface Citation {
  n: number
  chunk_id: string
  source: string
  source_title: string
  type: string
  location: Record<string, number | string>
  snippet: string
  open_url: string
  image_url?: string | null
}

export interface ConceptRef {
  concept_id: string
  name: string
  topic: string
  subject_id?: string | null
  mastery?: number | null
}

export interface QuestionPublic {
  id: string
  subject_id: string
  type: 'mcq' | 'short' | 'numerical'
  question: string
  options?: { id: string; text: string }[] | null
  topic: string
  concept_ids: string[]
  difficulty: number
  source_chunk_ids: string[]
  unit?: string | null
}

export interface ChatResponse {
  answer: string
  citations: Citation[]
  covered: boolean
  outside_note?: string | null
  concepts: ConceptRef[]
  check_question?: QuestionPublic | null
  check_quiz_id?: string | null
  debug?: Record<string, unknown> | null
}

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  citations?: Citation[]
  concepts?: ConceptRef[]
  covered?: boolean
  outsideNote?: string | null
  checkQuestion?: QuestionPublic | null
  checkQuizId?: string | null
  imageUrl?: string | null
  pending?: boolean
  error?: boolean
  failed?: boolean
}

export interface WeakPrereq {
  concept_id: string
  name: string
  mastery: number
  n_attempts?: number
}

export interface WeakConcept {
  concept_id: string
  name: string
  subject_id: string
  subject_name: string
  color: string
  mastery: number
  n_attempts: number
  weak_prerequisites: WeakPrereq[]
}

export interface NextAction {
  type: string
  concept_id: string | null
  concept_name: string | null
  subject_id: string | null
  title: string
  description: string
  cta: string
}

export interface SubjectSummary {
  subject_id: string
  name: string
  short_name: string
  color: string
  enrolled: boolean
  status?: 'active' | 'completed' | null
  active?: boolean
  exam_date?: string | null
  days_to_exam?: number | null
  priority: number
  daily_minutes: number
  mastery: number
  n_concepts: number
  n_chunks: number
  n_questions?: number
  n_mastered: number
  n_attempts?: number
  studied_count?: number
  started?: boolean
}

export interface Flashcard {
  front: string
  back: string
  concept_id: string
  citation: Citation
}

export interface LibraryFile {
  source: string
  subject_id: string
  title: string
  type: string
  n_chunks: number
}

export interface IngestJob {
  job_id: string
  status: 'queued' | 'running' | 'done' | 'error'
  progress: number
  message: string
}

export interface StreakData {
  current: number
  longest: number
  today_active: boolean
  active_today_count: number
  active_days_this_week: string[]
  week_start: string
  days: string[]
}

export interface DashboardData {
  student: { student_id: string; name: string; daily_minutes?: number }
  overall_mastery: number
  streak: StreakData
  backlog_count: number
  subjects: SubjectSummary[]
  weak_concepts: WeakConcept[]
  stuck: { concept: WeakConcept; prerequisite: WeakPrereq } | null
  next_action: NextAction
  next_exam: { subject_id: string; name: string; exam_date: string; days_to_exam: number } | null
  online_mode: { live_llm: boolean; vision: boolean; sarvam_voice: boolean; mode: 'live' | 'demo' }
}

export interface BacklogItem {
  id: number
  student_id: string
  subject_id?: string | null
  subject_name: string
  color: string
  concept_id?: string | null
  concept_name: string
  activity_type: string
  title: string
  reason?: string | null
  priority: number
  status: string
  created_at?: string | null
}

export interface LessonKeyPoint {
  label: string
  keywords: string[]
}

export interface LessonExample {
  prompt: string
  steps: string[]
  answer: string
}

export interface LessonPayload {
  concept_id: string
  name: string
  topic?: string | null
  subject_id?: string | null
  subject: { subject_id?: string | null; name: string; short_name: string; color: string }
  mastery: number
  lesson: {
    title: string
    summary: string
    sections: { heading: string; body: string }[]
    example?: LessonExample
    examples?: LessonExample[]
    takeaway: string
    common_mistake?: string
    teach_back_prompt?: string
    follow_up?: string
    key_points?: LessonKeyPoint[]
    detailed?: boolean
  }
  citations: Citation[]
  source_excerpt: string
}

export interface PlanItem {
  activity: 'learn' | 'quiz' | 'teach_back' | 'review'
  concept_id: string
  concept_name: string
  subject_id: string
  subject_name: string
  color: string
  minutes: number
  reason: string
  citation?: Citation | null
}

export interface PlanDay {
  date: string
  weekday: string
  is_today: boolean
  total_minutes: number
  items: PlanItem[]
}

export interface StudyPlan {
  student_id: string
  generated_for: string
  horizon_days: number
  subjects: {
    subject_id: string
    name: string
    color: string
    exam_date?: string | null
    days_to_exam?: number | null
    mastery: number
    n_concepts: number
    n_mastered: number
  }[]
  days: PlanDay[]
  notes: string[]
}

export interface TeachMeStep {
  id: number
  position: number
  step_type: 'lesson' | 'quiz' | 'teach_back' | 'review'
  concept_id: string
  concept_name: string
  subject_id: string
  subject_name: string
  color: string
  title: string
  status: 'pending' | 'completed' | 'skipped'
  estimated_minutes: number
  is_prerequisite_booster: boolean
}

export interface TeachMePlan {
  plan_id: string
  student_id: string
  subject_ids: string[]
  steps: TeachMeStep[]
  completed: number
  skipped: number
  total: number
  current_step?: TeachMeStep | null
  remaining_concept_ids?: string[]
  created_at?: string | null
  updated_at?: string | null
}

export interface TeachBackOut {
  session_id: string
  concept_id: string
  concept_name: string
  subject_id?: string | null
  strengths: string[]
  gaps: string[]
  rubric_coverage: number
  follow_up: string
  mastery_before: number
  citations: Citation[]
  source_excerpt: string
  evaluation_mode: string
}

export interface TeachBackFollowUpOut {
  session_id: string
  follow_up_correct: boolean
  feedback: string
  strengths: string[]
  gaps: string[]
  rubric_coverage: number
  mastery_before: number
  mastery_after: number
  cleared_backlog: number
}

export interface FeedbackItem {
  question_id: string
  correct: boolean
  score: number
  your_answer: string
  correct_answer: string
  explanation: string
  misconception?: string | null
  citations: Citation[]
}

export interface MasteryChange {
  concept_id: string
  name: string
  before: number
  after: number
}

export interface SubmitOut {
  quiz_id: string
  score: number
  n_correct: number
  n_total: number
  feedback: FeedbackItem[]
  mastery_changes: MasteryChange[]
}

export interface ReportData {
  quiz_id: string
  score: number
  by_topic: { topic: string; name: string; n_questions: number; accuracy: number }[]
  weak_concepts: {
    concept_id: string
    name: string
    topic: string
    mastery: number
    misconceptions: string[]
    review_citations: Citation[]
    weak_prerequisites: string[]
  }[]
  by_difficulty: Record<string, number>
  summary: string
  next_steps: string[]
}

export interface GraphData {
  subject_id?: string | null
  nodes: { id: string; name: string; topic: string; mastery?: number | null }[]
  edges: [string, string][]
  topics: { id: string; name: string }[]
}

export interface GraphRebuildResult {
  subject_id: string
  n_chunks: number
  n_concepts: number
  topics: number
  edges: number
}

export interface SourceData {
  chunk: {
    id: string
    subject_id: string
    text: string
    type: string
    source: string
    source_title: string
    location: Record<string, number | string>
    image_path?: string | null
    topic?: string | null
    concept_ids: string[]
  }
  open_url: string
  image_url?: string | null
  neighbors: (string | null)[]
}

export interface VisionSteps {
  transcription: string
  steps: { index: number; text: string; status: 'correct' | 'incorrect' | 'unclear'; feedback: string }[]
  final_value: string
  unit: string
  verdict: 'correct' | 'partially_correct' | 'incorrect' | 'unclear'
  overall_feedback: string
  mode: string
}
