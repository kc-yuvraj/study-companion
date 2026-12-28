import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  ArrowRight, BookOpen, ChevronDown, ChevronRight, GitBranch, Loader2, RefreshCw, RotateCcw, Search,
} from 'lucide-react'
import { api } from '../api'
import type { GraphData, SubjectSummary } from '../types'
import { pct } from '../lib/format'
import { MathText } from './MathText'

interface ConceptMapProps {
  studentId: string
  subjects: SubjectSummary[]
  onTeachMe: (conceptId: string) => void
  onTeachBack: (conceptId: string) => void
  onOpenSubjects: () => void
  notify?: (message: string) => void
}

export function ConceptMap({
  studentId, subjects, onTeachMe, onTeachBack, onOpenSubjects, notify,
}: ConceptMapProps) {
  const active = useMemo(
    () => subjects.filter((s) => s.enrolled && (s.status ?? 'active') === 'active'),
    [subjects],
  )
  const [subjectId, setSubjectId] = useState(() => active[0]?.subject_id || '')
  const [graph, setGraph] = useState<GraphData | null>(null)
  const [loading, setLoading] = useState(false)
  const [rebuilding, setRebuilding] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const [collapsedTopics, setCollapsedTopics] = useState<Set<string>>(new Set())

  useEffect(() => {
    if (!active.some((s) => s.subject_id === subjectId)) {
      setSubjectId(active[0]?.subject_id || '')
    }
  }, [active, subjectId])

  useEffect(() => {
    setSearch('')
    setCollapsedTopics(new Set())
  }, [subjectId])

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

  useEffect(() => {
    if (!graph) return
    if (graph.nodes.length > 25) {
      setCollapsedTopics(new Set(graph.nodes.map((n) => n.topic || 'general')))
    } else {
      setCollapsedTopics(new Set())
    }
  }, [graph])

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

  const query = search.trim().toLowerCase()
  const visibleGroups = useMemo(() => {
    if (!query) return grouped
    return grouped
      .map((group) => {
        if (group.name.toLowerCase().includes(query)) return group
        return { ...group, nodes: group.nodes.filter((n) => n.name.toLowerCase().includes(query)) }
      })
      .filter((group) => group.nodes.length > 0)
  }, [grouped, query])

  const toggleTopic = (id: string) => {
    setCollapsedTopics((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const expandAll = () => setCollapsedTopics(new Set())
  const collapseAll = () => setCollapsedTopics(new Set(grouped.map((g) => g.id)))

  const handleRebuild = async () => {
    if (!subjectId || rebuilding) return
    setRebuilding(true)
    setError(null)
    try {
      const result = await api.rebuildGraph(subjectId)
      notify?.(`Map rebuilt: ${result.n_concepts} concepts across ${result.topics} topic${result.topics === 1 ? '' : 's'}.`)
      await load(subjectId)
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Could not rebuild the concept map.'
      setError(message)
      notify?.(message)
    } finally {
      setRebuilding(false)
    }
  }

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
        <div className="map-toolbar-actions">
          <button
            type="button"
            className="text-button"
            onClick={() => void handleRebuild()}
            disabled={loading || rebuilding || !subjectId}
            title="Regenerate topics and prerequisite links from existing uploaded resources"
          >
            {rebuilding ? <Loader2 size={14} className="spin" /> : <RefreshCw size={14} />}
            {rebuilding ? 'Rebuilding…' : 'Rebuild map'}
          </button>
          <button type="button" className="text-button" onClick={() => void load(subjectId)} disabled={loading || rebuilding}>
            <RotateCcw size={14} /> Reload
          </button>
        </div>
      </div>

      {error && <div className="inline-alert"><span>{error}</span></div>}

      {graph && graph.nodes.length > 0 && !loading && (
        <div className="map-controls">
          <label className="search-input-wrap map-search">
            <Search size={15} />
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search concepts or topics"
              aria-label="Search concepts"
            />
          </label>
          <div className="map-controls-meta">
            <span className="muted small">{graph.nodes.length} concept{graph.nodes.length === 1 ? '' : 's'} · {grouped.length} topic{grouped.length === 1 ? '' : 's'}</span>
            {graph.nodes.length > 25 && (
              <>
                <button type="button" className="text-button" onClick={expandAll}>Expand all</button>
                <button type="button" className="text-button" onClick={collapseAll}>Collapse all</button>
              </>
            )}
          </div>
        </div>
      )}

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
          {visibleGroups.length === 0 ? (
            <div className="flash-empty">No concepts match “{search.trim()}”. Try a different search.</div>
          ) : (
            <div className={`map-topics ${graph.nodes.length > 25 ? 'is-compact' : ''}`}>
              {visibleGroups.map((topic) => {
                const collapsed = !query && collapsedTopics.has(topic.id)
                return (
                  <section key={topic.id} className={`map-topic ${collapsed ? 'is-collapsed' : ''}`}>
                    <header className="map-topic-head">
                      <button
                        type="button"
                        className="map-topic-toggle"
                        onClick={() => toggleTopic(topic.id)}
                        aria-expanded={!collapsed}
                      >
                        {collapsed ? <ChevronRight size={15} /> : <ChevronDown size={15} />}
                        <h4><MathText text={topic.name} /></h4>
                      </button>
                      <span>{topic.nodes.length} concept{topic.nodes.length === 1 ? '' : 's'}</span>
                    </header>
                    {collapsed ? (
                      <p className="map-topic-preview muted small">
                        {topic.nodes.slice(0, 3).map((node) => node.name).join(', ')}
                        {topic.nodes.length > 3 ? ` +${topic.nodes.length - 3} more` : ''}
                      </p>
                    ) : (
                      <div className="map-nodes">
                        {topic.nodes.map((node) => (
                          <div key={node.id} className="map-node">
                            <div className="map-node-main">
                              <span className="map-node-name"><MathText text={node.name} /></span>
                              <span className="map-node-mastery" title="Current mastery">{pct(node.mastery ?? 0.3)}</span>
                            </div>
                            <div className="map-node-actions">
                              <button
                                type="button"
                                className="btn btn-secondary btn-sm"
                                title={`Learn ${node.name} first with Teach Me`}
                                onClick={() => onTeachMe(node.id)}
                              >
                                <BookOpen size={13} /> Learn
                              </button>
                              <button
                                type="button"
                                className="btn btn-ghost btn-sm"
                                title={`Teach ${node.name} back`}
                                onClick={() => onTeachBack(node.id)}
                              >
                                Teach back <ArrowRight size={13} />
                              </button>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </section>
                )
              })}
            </div>
          )}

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
