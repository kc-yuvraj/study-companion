import { useCallback, useEffect, useMemo, useState } from 'react'
import { ArrowRight, GitBranch, RotateCcw } from 'lucide-react'
import { api } from '../api'
import type { GraphData, SubjectSummary } from '../types'
import { MathText } from './MathText'

interface ConceptMapProps {
  studentId: string
  subjects: SubjectSummary[]
  onTeachBack: (conceptId: string) => void
  onOpenSubjects: () => void
}

export function ConceptMap({ studentId, subjects, onTeachBack, onOpenSubjects }: ConceptMapProps) {
  const active = useMemo(
    () => subjects.filter((s) => s.enrolled && (s.status ?? 'active') === 'active'),
    [subjects],
  )
  const [subjectId, setSubjectId] = useState(() => active[0]?.subject_id || '')
  const [graph, setGraph] = useState<GraphData | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!active.some((s) => s.subject_id === subjectId)) {
      setSubjectId(active[0]?.subject_id || '')
    }
  }, [active, subjectId])

  const load = useCallback(async (sid: string) => {
    if (!sid) { setGraph(null); return }
    setLoading(true)
    setError(null)
    try {
      const res = await api.getGraph(sid, studentId)
      setGraph(res)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load the concept map.')
      setGraph(null)
    } finally {
      setLoading(false)
    }
  }, [studentId])

  useEffect(() => {
    void load(subjectId)
  }, [subjectId, load])

  const nodeName = useMemo(() => {
    const map = new Map<string, string>()
    graph?.nodes.forEach((n) => map.set(n.id, n.name))
    return map
  }, [graph])

  const grouped = useMemo(() => {
    if (!graph) return [] as { id: string; name: string; nodes: GraphData['nodes'] }[]
    const topicName = new Map(graph.topics.map((t) => [t.id, t.name]))
    const order: string[] = []
    const buckets = new Map<string, GraphData['nodes']>()
    graph.nodes.forEach((n) => {
      const key = n.topic || 'general'
      if (!buckets.has(key)) { buckets.set(key, []); order.push(key) }
      buckets.get(key)!.push(n)
    })
    return order.map((id) => ({ id, name: topicName.get(id) || id.replace(/_/g, ' '), nodes: buckets.get(id) || [] }))
  }, [graph])

  if (active.length === 0) {
    return (
      <div className="empty-state">
        <div className="empty-icon"><GitBranch size={22} /></div>
        <h3>No active subjects</h3>
        <p>Add a subject or reactivate a completed one to see its concept map.</p>
        <button type="button" className="btn btn-primary" onClick={onOpenSubjects}>Subjects &amp; Resources</button>
      </div>
    )
  }

  return (
    <div className="map-panel">
      <div className="map-toolbar">
        <div className="chip-row" role="group" aria-label="Concept map subject">
          {active.map((s) => (
            <button
              key={s.subject_id}
              type="button"
              className={`scope-chip ${subjectId === s.subject_id ? 'is-active' : ''}`}
              onClick={() => setSubjectId(s.subject_id)}
            >
              <span className="subject-dot" style={{ background: s.color }} /> {s.name}
            </button>
          ))}
        </div>
        <button type="button" className="text-button" onClick={() => void load(subjectId)} disabled={loading}>
          <RotateCcw size={14} /> Reload
        </button>
      </div>

      {error && <div className="inline-alert"><span>{error}</span></div>}

      {loading && (
        <div className="map-topics">
          {[0, 1, 2].map((i) => (
            <div key={i} className="map-topic"><div className="skeleton-line lg" /><div className="skeleton-line" /><div className="skeleton-line short" /></div>
          ))}
        </div>
      )}

      {!loading && !error && graph && graph.nodes.length === 0 && (
        <div className="flash-empty">No concepts are mapped for this subject yet. Upload notes for it, then reload.</div>
      )}

      {!loading && !error && graph && graph.nodes.length > 0 && (
        <>
          <div className="map-topics">
            {grouped.map((topic) => (
              <section key={topic.id} className="map-topic">
                <header className="map-topic-head">
                  <h4><MathText text={topic.name} /></h4>
                  <span>{topic.nodes.length} concept{topic.nodes.length === 1 ? '' : 's'}</span>
                </header>
                <div className="map-nodes">
                  {topic.nodes.map((node) => (
                    <button
                      key={node.id}
                      type="button"
                      className="map-node"
                      title={`Teach ${node.name} back`}
                      onClick={() => onTeachBack(node.id)}
                    >
                      <span><MathText text={node.name} /></span>
                      <ArrowRight size={14} />
                    </button>
                  ))}
                </div>
              </section>
            ))}
          </div>

          {graph.edges.length > 0 && (
            <section className="map-edges">
              <h4>Prerequisites</h4>
              <div className="map-edge-list">
                {graph.edges.map(([from, to], i) => (
                  <span key={`${from}-${to}-${i}`} className="map-edge">
                    <MathText text={nodeName.get(from) || from} />
                    <ArrowRight size={12} />
                    <MathText text={nodeName.get(to) || to} />
                  </span>
                ))}
              </div>
            </section>
          )}
        </>
      )}
    </div>
  )
}
