import React, { useEffect, useMemo, useState } from 'react'
import { api } from './lib/api'

const AGENTS = [
  { key: 'DocumentIngestionAgent', label: 'Ingestione documenti', desc: 'Appiattisce i PDF ed estrae gli elementi utili all analisi.', minProgress: 0 },
  { key: 'AssessmentParserAgent', label: 'Parser valutazione', desc: 'Ricostruisce struttura, domande e studenti dalla valutazione.', minProgress: 20 },
  { key: 'AnswerEvaluationAgent', label: 'Valutatore ragionamento', desc: 'Legge correttezza e tipo di ragionamento delle risposte.', minProgress: 35 },
  { key: 'MisconceptionDetectorAgent', label: 'Rilevatore errori', desc: 'Raggruppa i pattern ricorrenti e ordina gli errori concettuali.', minProgress: 50 },
  { key: 'StudentClusteringAgent', label: 'Clustering studenti', desc: 'Organizza gli studenti per profilo di comprensione.', minProgress: 68 },
  { key: 'TeacherActionAgent', label: 'Piano docente', desc: 'Deriva il prossimo intervento dal problema principale.', minProgress: 82 },
  { key: 'RecoveryGeneratorAgent', label: 'Recupero guidato', desc: 'Genera una sequenza di recupero coerente con il cluster dominante.', minProgress: 92 },
  { key: 'ReviewerAgent', label: 'Revisione finale', desc: 'Controlla coerenza tra diagnosi, gruppi e azioni.', minProgress: 98 },
]

const PROFILE_META = {
  strong: {
    label: 'Solida',
    reasoning: 'Coerente e accurato',
    color: 'var(--profile-green)',
    bgColor: 'rgba(46, 156, 95, 0.12)',
  },
  superficial: {
    label: 'Superficiale',
    reasoning: 'Superficiale (senza spiegazione)',
    color: 'var(--profile-blue)',
    bgColor: 'rgba(47, 114, 255, 0.12)',
  },
  confused: {
    label: 'Incerta',
    reasoning: 'Frammentato / incerto',
    color: 'var(--profile-yellow)',
    bgColor: 'rgba(216, 163, 38, 0.14)',
  },
  misconception: {
    label: 'Errore Concettuale',
    reasoning: 'Modello concettuale errato',
    color: 'var(--profile-red)',
    bgColor: 'rgba(216, 77, 58, 0.12)',
  },
}

const PROFILE_ORDER = ['strong', 'superficial', 'confused', 'misconception']

const emptyAssessment = {
  title: '',
  subject: '',
  class_name: '',
  learning_objective: '',
  questions: [],
  students: [],
  answer_matrix: [],
}

const statusLabel = {
  pending: 'In attesa',
  running: 'In corso',
  completed: 'Completata',
  failed: 'Errore',
}

const statusIcon = {
  pending: 'schedule',
  running: 'progress_activity',
  completed: 'check_circle',
  failed: 'error',
}

const severityLabel = (value) => ({ high: 'ALTA', medium: 'MEDIA', low: 'BASSA' }[value] || 'N/D')

const uniqueBy = (items, selector) => {
  const seen = new Set()
  return items.filter((item) => {
    const key = selector(item)
    if (!key || seen.has(key)) return false
    seen.add(key)
    return true
  })
}

const humanizeCluster = (cluster) => cluster?.label || cluster?.description || cluster?.misconception || 'Errore concettuale'

const clusterKey = (cluster) => cluster?.misconception || cluster?.label || cluster?.description || ''

const clusterWeight = (cluster) => cluster?.frequency ?? cluster?.students?.length ?? 0

const getAgentState = (trace, agent, currentAgent, overallStatus, progress) => {
  const entry = [...trace].reverse().find((item) => item.agent === agent.key)
  if (entry?.status === 'failed') return 'failed'
  if (entry?.status === 'completed') return 'completed'
  if (currentAgent === agent.key && overallStatus === 'running') return 'running'
  if (overallStatus === 'completed') return entry ? 'completed' : 'pending'
  if (entry) return 'completed'
  if (currentAgent && overallStatus === 'running') {
    const agentIdx = AGENTS.findIndex((item) => item.key === agent.key)
    const currentIdx = AGENTS.findIndex((item) => item.key === currentAgent)
    if (agentIdx > currentIdx) return 'pending'
    if (agentIdx === currentIdx) return 'running'
  }
  if (progress >= agent.minProgress && currentAgent === agent.key) return 'running'
  if (progress > agent.minProgress) return 'completed'
  return 'pending'
}

const getAgentProgress = (agent, index, currentAgent, overallStatus, progress) => {
  if (overallStatus === 'completed') return 100
  if (overallStatus === 'failed') return 0

  const nextAgent = AGENTS[index + 1]
  const start = agent.minProgress
  const end = nextAgent?.minProgress ?? 100
  const range = Math.max(end - start, 1)

  const agentIdx = AGENTS.findIndex((a) => a.key === agent.key)
  const currentIdx = AGENTS.findIndex((a) => a.key === currentAgent)

  if (currentAgent === agent.key && overallStatus === 'running') {
    return Math.max(6, Math.min(99, Math.round(((progress - start) / range) * 100)))
  }

  if (agentIdx < currentIdx) return 100
  if (progress >= end) return 100
  if (progress > start) return Math.max(8, Math.min(100, Math.round(((progress - start) / range) * 100)))
  return 0
}

export default function App() {
  const [run, setRun] = useState(null)
  const [loading, setLoading] = useState(false)
  const [extracting, setExtracting] = useState(false)
  const [extractionProgress, setExtractionProgress] = useState(0)
  const [extractionStatus, setExtractionStatus] = useState('')
  const [error, setError] = useState('')
  const [assessmentDraft, setAssessmentDraft] = useState(JSON.stringify(emptyAssessment, null, 2))
  const [polling, setPolling] = useState(false)
  const [activeView, setActiveView] = useState('insights')
  const [showUpload, setShowUpload] = useState(false)
  const [showReview, setShowReview] = useState(false)
  const [form, setForm] = useState({
    subject: 'Matematica',
    class_name: '1A',
    learning_objective: 'Comprendere le frazioni equivalenti',
  })
  const [files, setFiles] = useState([])
  const [studentFilter, setStudentFilter] = useState('all')
  const [studentSort, setStudentSort] = useState('score')

  const trace = run?.trace || []
  const currentAgent = run?.current_agent || ''
  const classSnapshot = run?.analysis?.class_snapshot || {}
  const primaryMisconception = run?.analysis?.primary_misconception || run?.analysis?.misconception_clusters?.[0] || null
  const sourceFilesCount = run?.source_files?.length || 0

  useEffect(() => {
    if (!polling || !run?.id) return undefined
    const timer = setInterval(async () => {
      try {
        const next = await api.getRun(run.id)
        setRun(next)
        if (next.status === 'completed') {
          setPolling(false)
          setActiveView('insights')
        } else if (next.status === 'failed') {
          setPolling(false)
        }
      } catch (err) {
        setError(err.message)
        setPolling(false)
      }
    }, 1200)
    return () => clearInterval(timer)
  }, [polling, run?.id])

  useEffect(() => {
    if (!extracting || !run?.id) return undefined
    const timer = setInterval(async () => {
      try {
        const next = await api.getRun(run.id)
        setExtractionProgress(next.progress || 0)
        if (next.status === 'review_required' || next.status === 'ready') {
          setExtracting(false)
          setRun(next)
          setAssessmentDraft(JSON.stringify(next.assessment || emptyAssessment, null, 2))
          setShowUpload(false)
          setShowReview(true)
        } else if (next.status === 'failed') {
          setExtracting(false)
          setError(next.errors?.[0] || 'Elaborazione PDF fallita')
        } else if (next.current_agent === 'DocumentIngestionAgent') {
          const totalFiles = next.source_files?.length || 1
          const estimatedProgress = Math.max(0, next.progress - 5)
          const range = 15
          const currentFile = Math.min(totalFiles, Math.max(1, Math.ceil((estimatedProgress / range) * totalFiles)))
          setExtractionStatus(`Elaborazione studente ${currentFile} di ${totalFiles}...`)
        }
      } catch (err) {
        setError(err.message)
        setExtracting(false)
      }
    }, 800)
    return () => clearInterval(timer)
  }, [extracting, run?.id])

  useEffect(() => {
    if (run?.assessment) {
      setAssessmentDraft(JSON.stringify(run.assessment, null, 2))
    }
  }, [run?.assessment])

  const totalStudents = run?.assessment?.students?.length || run?.analysis?.student_understanding_scores?.length || 0

  const profileDistribution = useMemo(() => {
    const snapshot = run?.analysis?.class_snapshot || {}
    return [
      { key: 'strong', label: 'Solida', value: snapshot.strong_understanding ?? 0, color: 'var(--profile-green)' },
      { key: 'superficial', label: 'Superficiale', value: snapshot.superficial_understanding ?? 0, color: 'var(--profile-blue)' },
      { key: 'confused', label: 'Incerta / Critica', value: (snapshot.confused ?? 0) + (snapshot.misconception ?? 0), color: 'var(--profile-red)' },
      { key: 'misconception', label: 'Errore Concettuale', value: snapshot.misconception ?? 0, color: 'var(--profile-yellow)' },
    ]
  }, [run?.analysis?.class_snapshot])

  const studentStats = useMemo(() => {
    const snapshot = run?.analysis?.class_snapshot || {}
    const total = run?.analysis?.student_understanding_scores?.length || 0
    const strong = snapshot.strong_understanding ?? 0
    const superficial = snapshot.superficial_understanding ?? 0
    const confused = snapshot.confused ?? 0
    const misconception = snapshot.misconception ?? 0
    return { total, strong, superficial, confused, misconception }
  }, [run?.analysis?.class_snapshot, run?.analysis?.student_understanding_scores])

  const primaryCoverage = totalStudents && primaryMisconception?.students?.length
    ? Math.round((primaryMisconception.students.length / totalStudents) * 100)
    : 0

  const classScoreLevel = (() => {
    const s = run?.analysis?.class_understanding_score
    if (s === undefined || s === null) return 'neutral'
    if (s >= 80) return 'success'
    if (s >= 60) return 'caution'
    if (s >= 40) return 'warning'
    return 'danger'
  })()

  const misconceptionBars = useMemo(() => {
    const items = []
    const seen = new Set()

    const addCluster = (cluster, isPrimary = false) => {
      if (!cluster) return
      const key = clusterKey(cluster)
      if (!key || seen.has(key)) return
      seen.add(key)
      items.push({
        key: key || (isPrimary ? 'primary' : `cluster-${items.length}`),
        label: humanizeCluster(cluster),
        value: clusterWeight(cluster),
        severity: cluster.severity,
        students: cluster.students || [],
        description: cluster.description || '',
      })
    }

    addCluster(primaryMisconception, true)
    ;(run?.analysis?.misconception_clusters || []).forEach((cluster) => addCluster(cluster))

    const ordered = items.sort((a, b) => b.value - a.value)
    const top = ordered.slice(0, 4)
    const total = top.reduce((sum, item) => sum + item.value, 0) || 1
    return top.map((item) => ({
      ...item,
      percent: Math.round((item.value / total) * 100),
    }))
  }, [primaryMisconception, run?.analysis?.misconception_clusters])

  const studentRows = useMemo(() => {
    const source = run?.analysis?.student_understanding_scores || []
    let rows = uniqueBy(source, (item) => item.student_name || item.name)
      .map((item) => {
        const profileKey = PROFILE_ORDER.includes(item.group) ? item.group : (PROFILE_ORDER.includes(item.reasoning_profile) ? item.reasoning_profile : 'confused')
        const meta = PROFILE_META[profileKey] || PROFILE_META.confused
        return {
          id: item.student_id || item.id || 'N/D',
          name: item.student_name || item.name || 'Studente',
          profileKey,
          profileLabel: meta.label,
          reasoning: meta.reasoning,
          score: item.understanding_score ?? 0,
          summary: item.summary || '',
        }
      })

    if (studentFilter !== 'all') {
      rows = rows.filter(row => row.profileKey === studentFilter)
    }

    rows.sort((a, b) => {
      if (studentSort === 'score') return b.score - a.score
      if (studentSort === 'name') return a.name.localeCompare(b.name, 'it')
      return 0
    })

    return rows
  }, [run?.analysis?.student_understanding_scores, studentFilter, studentSort])

  const teacherActionPlan = useMemo(() => run?.analysis?.teacher_action_plan || [], [run?.analysis?.teacher_action_plan])

  const openUploadModal = () => setShowUpload(true)

  const startSample = async () => {
    setLoading(true)
    setError('')
    try {
      const created = await api.sampleRun()
      setRun({ id: created.run_id, status: created.status, current_agent: created.current_agent, progress: created.progress })
      setExtractionProgress(created.progress)
      setExtractionStatus('Elaborazione file sample...')
      setExtracting(true)
      setShowUpload(false)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  const handleUpload = async (e) => {
    e.preventDefault()
    setLoading(true)
    setError('')
    try {
      if (!files.length) throw new Error('Seleziona almeno un PDF')
      const formData = new FormData()
      formData.append('subject', form.subject)
      formData.append('class_name', form.class_name)
      formData.append('learning_objective', form.learning_objective)
      files.forEach((item) => formData.append('pdf_files', item))
      const created = await api.createRun(formData)
      setRun({ id: created.run_id, status: created.status, current_agent: created.current_agent, progress: created.progress })
      setExtractionProgress(created.progress)
      setExtractionStatus('Avvio elaborazione...')
      setExtracting(true)
      setShowUpload(false)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  const handleConfirmExtraction = async () => {
    if (!run?.id) return
    setLoading(true)
    setError('')
    try {
      const parsed = JSON.parse(assessmentDraft)
      await api.reviewExtraction(run.id, parsed)
      const started = await api.analyzeRun(run.id)
      setRun((current) => ({ ...current, ...started, status: started.status }))
setActiveView('workflows')
      setPolling(true)
      setShowReview(false)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  const exportMarkdown = async () => {
    if (!run?.id) return
    const markdown = await api.exportMarkdown(run.id)
    const blob = new Blob([markdown], { type: 'text/markdown;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `${run.assessment?.title || 'report'}.md`
    link.click()
    URL.revokeObjectURL(url)
  }

  const topCardText = primaryMisconception
    ? (primaryMisconception.description || primaryMisconception.label || 'Nessuna misconcezione dominante')
    : 'Nessuna misconcezione dominante'

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="sidebar-brand">
          <div className="brand-mark">
            <span className="material-symbols-outlined">psychology_alt</span>
          </div>
          <div>
            <div className="brand-title">Learning Insight Loop</div>
            <div className="brand-subtitle">Motore diagnostico per docenti</div>
          </div>
        </div>

        <nav className="sidebar-nav">
          <button className={`nav-item ${activeView === 'dashboard' ? 'active' : ''}`} type="button" onClick={() => setActiveView('dashboard')}>
            <span className="material-symbols-outlined">dashboard</span>
            <span>Dashboard</span>
          </button>
          <button className={`nav-item ${activeView === 'uploads' ? 'active' : ''}`} type="button" onClick={openUploadModal}>
            <span className="material-symbols-outlined">upload_file</span>
            <span>Caricamenti</span>
          </button>
          <button className={`nav-item ${activeView === 'workflows' ? 'active' : ''}`} type="button" onClick={() => setActiveView('workflows')}>
            <span className="material-symbols-outlined">hub</span>
            <span>Workflow agenti</span>
          </button>
          <button className={`nav-item ${activeView === 'insights' ? 'active' : ''}`} type="button" onClick={() => setActiveView('insights')}>
            <span className="material-symbols-outlined">analytics</span>
            <span>Insight</span>
          </button>
        </nav>

        <div className="sidebar-footer">
          {run?.source_files?.[0] ? (
            <div className="file-card">
              <div className="file-card-top">
                <span className="material-symbols-outlined">description</span>
                <span className="file-card-name">{run.source_files[0]}</span>
              </div>
              <div className="file-card-state">
                <span className="state-pill">{run?.status === 'completed' ? 'Analisi completa' : run?.status === 'running' ? 'Analisi in corso' : 'In attesa'}</span>
              </div>
            </div>
          ) : null}

          <div className="sidebar-actions">
            {run?.review?.final_report ? (
              <button className="sidebar-action primary" type="button" onClick={exportMarkdown}>
                Esporta report
              </button>
            ) : run?.assessment ? (
              <>
                <button className="sidebar-action" type="button" onClick={() => setShowReview(true)} disabled={loading}>
                  Rivedi estrazione
                </button>
                <button className="sidebar-action primary" type="button" onClick={handleConfirmExtraction} disabled={loading}>
                  {loading ? 'Esecuzione...' : 'Avvia analisi'}
                </button>
              </>
            ) : (
              <button className="sidebar-action primary" type="button" onClick={openUploadModal}>
                Nuova analisi
              </button>
            )}
          </div>

          <button className="nav-item subtle" type="button" onClick={openUploadModal}>
            <span className="material-symbols-outlined">add_circle</span>
            <span>Nuova analisi</span>
          </button>
        </div>
      </aside>

      <div className="content-shell">
        <header className="topbar">
          <div>
            <div className="eyebrow">Insights Dashboard</div>
            <h1>Approfondimenti</h1>
            <p className="topbar-subtitle">{run?.assessment?.title || 'Diagnosi didattica della classe'}</p>
          </div>
          <div className="topbar-meta">
            <span className={`status-pill ${run?.status || 'pending'}`}>
              <span className="material-symbols-outlined">{statusIcon[run?.status] || 'schedule'}</span>
              {statusLabel[run?.status] || 'In attesa'}
            </span>
            {run?.assessment?.subject ? <span className="meta-chip">{run.assessment.subject} · {run.assessment.class_name}</span> : null}
          </div>
        </header>

        {error ? <div className="error-banner">{error}</div> : null}

        <main className="main-content">
          {activeView === 'insights' ? (
            <section className="insights-page">
              <div className="top-metrics">
                <article className="metric-card highlight understanding">
                  <div className="metric-head">
                    <div className={`metric-icon ${classScoreLevel}`}>
                      <span className="material-symbols-outlined">school</span>
                    </div>
                    <span className="metric-kicker">Livello di comprensione della classe</span>
                  </div>
                  <div className="class-score">
                    <div className="class-score-value">
                      {run?.analysis?.class_understanding_score ?? '--'}
                      <span className="class-score-unit">%</span>
                    </div>
                    <div className="class-score-label">{run?.analysis?.class_understanding_label || 'N/D'}</div>
                    {(run?.analysis?.class_understanding_score ?? 100) < 60 ? (
                      <p className="class-score-hint">
                        {topCardText && topCardText !== 'Nessuna misconcezione dominante'
                          ? `Penalizzato da: ${topCardText}`
                          : 'Comprensione da rafforzare con interventi mirati'}
                      </p>
                    ) : null}
                  </div>
                </article>

                <article className="metric-card">
                  <div className="metric-head">
                    <div className="metric-icon danger">
                      <span className="material-symbols-outlined">target</span>
                    </div>
                    <span className="metric-kicker">Ostacolo principale</span>
                  </div>
                  <h2>{topCardText}</h2>
                  {primaryCoverage ? <p>Coinvolge {primaryCoverage}% degli studenti</p> : <p>Coinvolge gli studenti del cluster dominante</p>}
                </article>
              </div>

              <div className="chart-grid">
                <article className="panel-card distribution-card">
                  <div className="panel-header">
                    <div>
                      <div className="panel-kicker">Distribuzione profili</div>
                      <h3>Comprensione della classe</h3>
                    </div>
                  </div>
                  <div className="distribution-layout">
                    <div className="donut-wrap">
                      <div
                        className="donut"
                        style={{
                          background: profileDistribution.some((item) => item.value > 0)
                            ? `conic-gradient(${profileDistribution
                                .map((item, index) => {
                                  const previous = profileDistribution.slice(0, index).reduce((sum, current) => sum + current.value, 0)
                                  const total = profileDistribution.reduce((sum, current) => sum + current.value, 0) || 1
                                  const start = (previous / total) * 360
                                  const end = ((previous + item.value) / total) * 360
                                  return `${item.color} ${start}deg ${end}deg`
                                })
                                .join(', ')})`
                            : 'conic-gradient(#e5e7eb 0deg 360deg)',
                        }}
                      >
                        <div className="donut-hole">
                          <span>Class</span>
                          <strong>{totalStudents || 0}</strong>
                          <small>studenti</small>
                        </div>
                      </div>
                    </div>

                    <div className="legend-list">
                      {profileDistribution.map((item) => (
                        <div key={item.key} className="legend-item">
                          <span className="legend-swatch" style={{ background: item.color }} />
                          <div>
                            <strong>{item.label}</strong>
                            <span>{item.value}%</span>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                </article>

                <article className="panel-card errors-card">
                  <div className="panel-header">
                    <div>
                      <div className="panel-kicker">Principali errori concettuali</div>
                      <h3>Ordine per impatto</h3>
                    </div>
                  </div>

                  <div className="error-bars">
                    {misconceptionBars.length ? misconceptionBars.map((item) => (
                      <div key={item.key} className="error-row">
                        <div className="error-row-top">
                          <span className="error-label">{item.label}</span>
                          <span className="error-value">{item.percent}%</span>
                        </div>
                        <div className="bar-track">
                          <div className="bar-fill" style={{ width: `${Math.max(item.percent, 8)}%` }} />
                        </div>
                      </div>
                    )) : (
                      <div className="empty-state compact">
                        <span className="material-symbols-outlined">bar_chart</span>
                        <p>Nessun errore concettuale disponibile</p>
                      </div>
                    )}
                  </div>
                </article>
              </div>

              <div className="plan-section">
                <div className="section-heading">
                  <div>
                    <div className="panel-kicker">Piano docente</div>
                    <h3>Interventi pronti per l'aula</h3>
                  </div>
                </div>

                <div className="playbook-grid">
                  {teacherActionPlan.slice(0, 2).map((action, index) => (
                    <article key={`${action.title}-${index}`} className="playbook-card">
                      {action.is_short_follow_up ? (
                        <>
                          <div className="playbook-head">
                            <div className="playbook-badge">Follow-up</div>
                            {action.duration_minutes ? <span className="duration-pill">{action.duration_minutes} min</span> : null}
                          </div>
                          <h4>{action.title}</h4>
                          {action.objective ? <p className="playbook-objective">{action.objective}</p> : null}
                          {action.teacher_prompt?.[0] ? <p className="playbook-objective">Prompt: {action.teacher_prompt[0]}</p> : null}
                          {action.fast_exit_check?.[0] ? <p className="playbook-objective">Verifica: {action.fast_exit_check[0]}</p> : null}
                          {action.domani_in_classe ? <p className="playbook-objective">Domani in classe: {action.domani_in_classe}</p> : null}
                        </>
                      ) : (
                        <>
                      <div className="playbook-head">
                        <div className="playbook-badge">Intervento {index + 1}</div>
                        {action.duration_minutes ? <span className="duration-pill">{action.duration_minutes} min</span> : null}
                      </div>

                      <h4>{action.title}</h4>
                      {action.priority ? <p className="playbook-objective">Priorità: {action.priority}</p> : null}
                      {action.error_type ? <p className="playbook-objective">Tipo di errore: {action.error_type}</p> : null}
                      {action.content_misconception_summary ? <p className="playbook-objective">Misconcezione di contenuto: {action.content_misconception_summary}</p> : null}
                      {action.objective ? <p className="playbook-objective">Correggere la misconcezione: {action.objective.replace('Correggere la misconcezione: ', '')}</p> : null}
                      {action.perche_succede_questo_errore ? <p className="playbook-objective">Perché succede questo errore: {action.perche_succede_questo_errore}</p> : null}
                      {action.why_this_helps ? <p className="playbook-objective">Perché aiuta: {action.why_this_helps}</p> : null}
                      {action.ready_to_use_example ? <p className="playbook-objective">Esempio concreto: {action.ready_to_use_example}</p> : null}
                      {action.concrete_example ? <p className="playbook-objective">Esempio del dataset: {action.concrete_example}</p> : null}

                      {action.board_text && action.board_text.length > 0 ? (
                        <div className="playbook-observe">
                          <span className="observe-label">Lavagna</span>
                          <ul>
                            {action.board_text.map((line, bi) => <li key={bi}>{line}</li>)}
                          </ul>
                        </div>
                      ) : null}

                      {action.expected_student_say && action.expected_student_say.length > 0 ? (
                        <div className="playbook-observe">
                          <span className="observe-label">Cosa diranno gli studenti</span>
                          <ul>
                            {action.expected_student_say.map((line, ei) => <li key={ei}>{line}</li>)}
                          </ul>
                        </div>
                      ) : null}

                      {action.teacher_reaction_steps && action.teacher_reaction_steps.length > 0 ? (
                        <div className="playbook-observe">
                          <span className="observe-label">Reazione docente</span>
                          <ul>
                            {action.teacher_reaction_steps.map((line, ti) => <li key={ti}>{line}</li>)}
                          </ul>
                        </div>
                      ) : null}

                      {action.steps && action.steps.length > 0 ? (
                        <div className="playbook-steps">
                          <div className="steps-label">Passi in aula</div>
                          <ol className="steps-list">
                            {action.steps.map((step, si) => (
                              <li key={si}>
                                <span className="step-instruction">{step.instruction}</span>
                                {step.prompt ? (
                                  <div className="step-prompt">
                                    <span className="prompt-icon">💬</span> {step.prompt}
                                  </div>
                                ) : null}
                              </li>
                            ))}
                          </ol>
                        </div>
                      ) : null}

                      {action.key_question ? (
                        <div className="playbook-key-question">
                          <span className="key-q-label">Domanda chiave</span>
                          <p>{action.key_question}</p>
                        </div>
                      ) : null}

                      {action.what_to_observe && action.what_to_observe.length > 0 ? (
                        <div className="playbook-observe">
                          <span className="observe-label">Cosa osservare</span>
                          <ul>
                            {action.what_to_observe.map((item, oi) => (
                              <li key={oi}>{item}</li>
                            ))}
                          </ul>
                        </div>
                      ) : null}

                      {action.typical_error_to_correct ? (
                        <div className="playbook-error">
                          <span className="error-label">Errore da correggere</span>
                          <p>{action.typical_error_to_correct}</p>
                        </div>
                      ) : null}

                      {action.fast_exit_check && action.fast_exit_check.length > 0 ? (
                        <div className="playbook-observe">
                          <span className="observe-label">Verifica lampo</span>
                          <ul>
                            {action.fast_exit_check.map((item, fi) => (
                              <li key={fi}>{item}</li>
                            ))}
                          </ul>
                        </div>
                      ) : null}

                      {action.teacher_prompt && action.teacher_prompt.length > 0 ? (
                        <div className="playbook-observe">
                          <span className="observe-label">Prompt del docente</span>
                          <ul>
                            {action.teacher_prompt.map((item, pi) => (
                              <li key={pi}>{item}</li>
                            ))}
                          </ul>
                        </div>
                      ) : null}

                      {action.simulazione_in_aula ? (
                        <div className="playbook-observe">
                          <span className="observe-label">Simulazione in aula</span>
                          <div className="simulation-block">
                            {action.simulazione_in_aula.teacher_action?.length ? (
                              <div>
                                <strong>Azione docente</strong>
                                <ul>{action.simulazione_in_aula.teacher_action.map((line, si) => <li key={si}>{line}</li>)}</ul>
                              </div>
                            ) : null}
                            {action.simulazione_in_aula.expected_student_mistakes?.length ? (
                              <div>
                                <strong>Errori attesi</strong>
                                <ul>{action.simulazione_in_aula.expected_student_mistakes.map((line, ei) => <li key={ei}>{line}</li>)}</ul>
                              </div>
                            ) : null}
                            {action.simulazione_in_aula.correction_flow?.length ? (
                              <div>
                                <strong>Flusso di correzione</strong>
                                <ul>{action.simulazione_in_aula.correction_flow.map((line, ci) => <li key={ci}>{line}</li>)}</ul>
                              </div>
                            ) : null}
                          </div>
                        </div>
                      ) : null}

                      {action.perche_succede_questo_errore ? (
                        <div className="playbook-observe">
                          <span className="observe-label">Perché succede questo errore</span>
                          <p>{action.perche_succede_questo_errore}</p>
                        </div>
                      ) : null}

                      {action.domani_in_classe ? (
                        <div className="playbook-observe">
                          <span className="observe-label">Domani in classe</span>
                          <p>{action.domani_in_classe}</p>
                        </div>
                      ) : null}

                      {action.target_students && action.target_students.length > 0 ? (
                        <div className="playbook-target">
                          <span className="target-label">Studenti target</span>
                          <p>{action.target_students.join(", ")}</p>
                        </div>
                      ) : null}
                        </>
                      )}
                    </article>
                  ))}
                </div>
              </div>

              <article className="panel-card table-card">
                <div className="panel-header table-header">
                  <div>
                    <div className="panel-kicker">Studenti</div>
                    <h3>Profili di comprensione e ragionamento</h3>
                  </div>
                </div>

                <div className="stats-overview">
                  <div className="stats-card">
                    <div className="stats-card-content">
                      <span className="stats-label">Totale Studenti</span>
                      <strong className="stats-value">{studentStats.total}</strong>
                    </div>
                    <div className="stats-icon-wrap total">
                      <span className="material-symbols-outlined">group</span>
                    </div>
                  </div>
                  <div className="stats-card border-left-green">
                    <div className="stats-card-content">
                      <span className="stats-label">Solida</span>
                      <strong className="stats-value">{Math.round((studentStats.strong / 100) * studentStats.total)}</strong>
                    </div>
                    <div className="stats-icon-wrap green">
                      <span className="material-symbols-outlined">check_circle</span>
                    </div>
                  </div>
                  <div className="stats-card border-left-blue">
                    <div className="stats-card-content">
                      <span className="stats-label">Superficiale</span>
                      <strong className="stats-value">{Math.round((studentStats.superficial / 100) * studentStats.total)}</strong>
                    </div>
                    <div className="stats-icon-wrap blue">
                      <span className="material-symbols-outlined">info</span>
                    </div>
                  </div>
                  <div className="stats-card border-left-red">
                    <div className="stats-card-content">
                      <span className="stats-label">Incerta / Critica</span>
                      <strong className="stats-value">{Math.round(((studentStats.confused + studentStats.misconception) / 100) * studentStats.total)}</strong>
                    </div>
                    <div className="stats-icon-wrap red">
                      <span className="material-symbols-outlined">warning</span>
                    </div>
                  </div>
                </div>

                <div className="student-table-container">
                  <div className="table-controls">
                    <div className="filter-buttons">
                      <button
                        className={`filter-btn ${studentFilter === 'all' ? 'active' : ''}`}
                        onClick={() => setStudentFilter('all')}
                      >
                        Tutti
                      </button>
                      <button
                        className={`filter-btn ${studentFilter === 'strong' ? 'active' : ''}`}
                        onClick={() => setStudentFilter('strong')}
                      >
                        Solida
                      </button>
                      <button
                        className={`filter-btn ${studentFilter === 'superficial' ? 'active' : ''}`}
                        onClick={() => setStudentFilter('superficial')}
                      >
                        Superficiale
                      </button>
                      <button
                        className={`filter-btn ${studentFilter === 'misconception' ? 'active' : ''}`}
                        onClick={() => setStudentFilter('misconception')}
                      >
                        Errore Concettuale
                      </button>
                      <button
                        className={`filter-btn ${studentFilter === 'confused' ? 'active' : ''}`}
                        onClick={() => setStudentFilter('confused')}
                      >
                        Incerta
                      </button>
                    </div>
                    <div className="sort-controls">
                      <span className="sort-label">Ordina per:</span>
                      <select
                        className="sort-select"
                        value={studentSort}
                        onChange={(e) => setStudentSort(e.target.value)}
                      >
                        <option value="score">Punteggio (Alto-Basso)</option>
                        <option value="name">Nome (A-Z)</option>
                        <option value="profile">Profilo</option>
                      </select>
                    </div>
                  </div>

                  <div className="student-table-wrap">
                    <table className="student-table">
                      <thead>
                        <tr>
                          <th>Studente</th>
                          <th>Profilo Ragionamento</th>
                          <th>Punteggio</th>
                          <th>Punto Critico</th>
                          <th className="text-right">Azioni</th>
                        </tr>
                      </thead>
                      <tbody>
                        {studentRows.length ? studentRows.map((row) => (
                          <tr key={row.id || row.name}>
                            <td>
                              <div className="student-cell">
                                <div className="student-avatar">{row.name.split(' ').map(n => n[0]).join('').substring(0, 2).toUpperCase()}</div>
                                <div>
                                  <p className="student-name">{row.name}</p>
                                  <p className="student-id">ID: {row.id}</p>
                                </div>
                              </div>
                            </td>
                            <td>
                              <span
                                className={`profile-badge ${row.profileKey}`}
                                style={{
                                  background: PROFILE_META[row.profileKey]?.bgColor,
                                  color: PROFILE_META[row.profileKey]?.color,
                                }}
                              >
                                {row.profileLabel}
                              </span>
                            </td>
                            <td>
                              <div className="score-cell">
                                <span className="score-value">{row.score}/100</span>
                                <div className="score-bar">
                                  <div
                                    className={`score-bar-fill ${row.profileKey}`}
                                    style={{ width: `${row.score}%` }}
                                  />
                                </div>
                              </div>
                            </td>
                            <td>
                              <p className="critical-point" title={row.summary}>{row.summary || '-'}</p>
                            </td>
                            <td className="text-right">
                              <button className="action-btn">
                                <span className="material-symbols-outlined">open_in_new</span>
                              </button>
                            </td>
                          </tr>
                        )) : (
                          <tr>
                            <td colSpan="5">
                              <div className="empty-state table-empty">
                                <span className="material-symbols-outlined">person_search</span>
                                <p>Nessuno studente disponibile</p>
                              </div>
                            </td>
                          </tr>
                        )}
                      </tbody>
                    </table>
                  </div>

                  <div className="table-pagination">
                    <p className="pagination-info">Mostrando {Math.min(studentRows.length, 5)} di {studentStats.total} studenti</p>
                    <div className="pagination-controls">
                      <button className="pagination-btn" disabled>
                        <span className="material-symbols-outlined">chevron_left</span>
                      </button>
                      <button className="pagination-btn">
                        <span className="material-symbols-outlined">chevron_right</span>
                      </button>
                    </div>
                  </div>
                </div>
              </article>
            </section>
          ) : null}

          {activeView === 'workflows' ? (
            <section className="legacy-view">
              <div className="section-heading">
                <div>
                  <div className="panel-kicker">Workflow agenti</div>
                  <h3>Stato della pipeline diagnostica</h3>
                </div>
              </div>
              <div className="workflow-grid">
                {AGENTS.map((agent, index) => {
                  const state = run ? getAgentState(trace, agent, currentAgent, run.status, run.progress || 0) : 'pending'
                  const progressValue = run ? getAgentProgress(agent, index, currentAgent, run.status, run.progress || 0) : 0
                  return (
                    <article key={agent.key} className={`agent-card ${state}`}>
                      <div className="agent-icon-wrap">
                        <span className={`material-symbols-outlined ${state === 'running' ? 'spin' : 'filled'}`}>{state === 'completed' ? 'check_circle' : statusIcon[state]}</span>
                      </div>
                      <div className="agent-copy">
                        <div className="agent-topline">
                          <span>Agente</span>
                          <strong>{statusLabel[state]}</strong>
                        </div>
                        <h4>{agent.label}</h4>
                        <p>{agent.desc}</p>
                        <div className="agent-progress">
                          <div className="agent-progress-meta">
                            <span>Avanzamento</span>
                            <strong>{state === 'pending' ? '0%' : `${progressValue}%`}</strong>
                          </div>
                          <div className="agent-progress-track">
                            <div className={`agent-progress-fill ${state}`} style={{ width: `${progressValue}%` }} />
                          </div>
                        </div>
                      </div>
                    </article>
                  )
                })}
              </div>
            </section>
          ) : null}

          {activeView === 'dashboard' ? (
            <section className="legacy-view">
              <div className="section-heading">
                <div>
                  <div className="panel-kicker">Dashboard</div>
                  <h3>Dettagli valutazione</h3>
                </div>
              </div>
              <div className="dashboard-mini-grid">
                <article className="panel-card mini-card">
                  <h4>Informazioni</h4>
                  {run?.assessment ? (
                    <div className="mini-list">
                      <div><span>Materia</span><strong>{run.assessment.subject}</strong></div>
                      <div><span>Classe</span><strong>{run.assessment.class_name}</strong></div>
                      <div><span>Obiettivo</span><strong>{run.assessment.learning_objective}</strong></div>
                      <div><span>Domande</span><strong>{run.assessment.questions?.length || 0}</strong></div>
                    </div>
                  ) : (
                    <div className="empty-state compact">
                      <span className="material-symbols-outlined">info</span>
                      <p>Nessuna valutazione caricata</p>
                    </div>
                  )}
                </article>

                <article className="panel-card mini-card">
                  <h4>Domande</h4>
                  {run?.assessment?.questions?.length ? (
                    <div className="mini-list questions-list">
                      {run.assessment.questions.map((question) => (
                        <div key={question.index || question.text} className="question-row">
                          <span>Q{question.index}</span>
                          <strong>{question.text}</strong>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="empty-state compact">
                      <span className="material-symbols-outlined">quiz</span>
                      <p>Nessuna domanda disponibile</p>
                    </div>
                  )}
                </article>
              </div>
            </section>
          ) : null}
        </main>
      </div>

      {extracting ? (
        <div className="modal-overlay">
          <div className="modal">
            <div className="modal-header">
              <h2>Elaborazione PDF</h2>
            </div>
            <div className="modal-body">
              <div className="extraction-progress">
                <div className="progress-track">
                  <div className="progress-fill" style={{ width: `${extractionProgress}%` }} />
                </div>
                <div className="progress-labels">
                  <span>{extractionStatus || `Elaborazione in corso ${extractionProgress}%`}</span>
                  <span>{extractionProgress}%</span>
                </div>
                <p className="progress-hint">Elaborazione dei PDF in corso. Questa operazione potrebbe richiedere qualche secondo.</p>
              </div>
            </div>
          </div>
        </div>
      ) : null}

      {showUpload ? (
        <div className="modal-overlay" onClick={() => setShowUpload(false)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h2>Carica valutazione</h2>
              <button className="modal-close" type="button" onClick={() => setShowUpload(false)}>
                <span className="material-symbols-outlined">close</span>
              </button>
            </div>
            <div className="sample-section">
              <button className="sample-btn" type="button" onClick={startSample} disabled={loading}>
                <span className="material-symbols-outlined">science</span>
                Prova classe sample
              </button>
            </div>
            <form onSubmit={handleUpload}>
              <div className="modal-body">
                <label className="field">
                  <span>Materia</span>
                  <input value={form.subject} onChange={(e) => setForm((current) => ({ ...current, subject: e.target.value }))} />
                </label>
                <label className="field">
                  <span>Classe</span>
                  <input value={form.class_name} onChange={(e) => setForm((current) => ({ ...current, class_name: e.target.value }))} />
                </label>
                <label className="field">
                  <span>Obiettivo di apprendimento</span>
                  <textarea rows="2" value={form.learning_objective} onChange={(e) => setForm((current) => ({ ...current, learning_objective: e.target.value }))} />
                </label>
                <label className="file-drop">
                  <input type="file" accept="application/pdf" multiple onChange={(e) => setFiles(Array.from(e.target.files || []))} />
                  <span>{files.length ? `${files.length} PDF selezionati` : 'Trascina i PDF qui o clicca per sfogliare'}</span>
                </label>
              </div>
              <div className="modal-footer">
                <button type="button" className="btn-secondary" onClick={() => setShowUpload(false)}>Annulla</button>
                <button type="submit" className="btn-primary" disabled={loading || !files.length}>
                  {loading ? 'Elaborazione...' : 'Carica e avvia'}
                </button>
              </div>
            </form>
          </div>
        </div>
      ) : null}

      {showReview ? (
        <div className="modal-overlay" onClick={() => setShowReview(false)}>
          <div className="modal modal-lg" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h2>Rivedi estrazione</h2>
              <button className="modal-close" type="button" onClick={() => setShowReview(false)}>
                <span className="material-symbols-outlined">close</span>
              </button>
            </div>
            <div className="modal-body">
              <textarea
                className="json-editor"
                value={assessmentDraft}
                onChange={(e) => setAssessmentDraft(e.target.value)}
                rows={20}
              />
              <p className="hint">Modifica solo i campi gia presenti nella struttura backend.</p>
            </div>
            <div className="modal-footer">
              <button type="button" className="btn-secondary" onClick={() => setShowReview(false)}>Annulla</button>
              <button type="button" className="btn-primary" onClick={handleConfirmExtraction} disabled={loading}>Conferma e avvia analisi</button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  )
}
