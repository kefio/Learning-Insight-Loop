import React, { useEffect, useState } from 'react'
import { api } from './lib/api'

const AGENTS = [
  { key: 'DocumentIngestionAgent', label: 'Ingestione Documenti', desc: 'Appiattimento livelli PDF ed estrazione marker grafia.', minProgress: 0 },
  { key: 'AssessmentParserAgent', label: 'Parser Valutazione', desc: 'Parsing struttura valutazione ed estrazione domande.', minProgress: 20 },
  { key: 'AnswerEvaluationAgent', label: 'Valutatore Ragionamento', desc: 'Analisi semantica di correttezza e tipo di ragionamento.', minProgress: 35 },
  { key: 'MisconceptionDetectorAgent', label: 'Aggregatore Errori Concettuali', desc: 'Raggruppamento dei pattern ricorrenti e priorità degli errori.', minProgress: 50 },
  { key: 'StudentClusteringAgent', label: 'Clustering Studenti', desc: 'Raggruppamento per profilo di ragionamento, non solo per correttezza.', minProgress: 68 },
  { key: 'TeacherActionAgent', label: 'Piano Docente', desc: 'Suggerimenti didattici guidati dalla misconcezione principale.', minProgress: 82 },
  { key: 'RecoveryGeneratorAgent', label: 'Generatore Recupero', desc: 'Redazione guida correttiva personalizzata.', minProgress: 92 },
  { key: 'ReviewerAgent', label: 'Revisione Finale', desc: 'Controllo coerenza del report e della priorità didattica.', minProgress: 98 },
]

const agentStatusFromTrace = (trace, agent, currentAgent, overallStatus, progress) => {
  // Se l'agente è nel trace con status failed
  const entry = [...trace].reverse().find((item) => item.agent === agent.key)
  if (entry?.status === 'failed') return 'failed'
  if (entry?.status === 'completed') return 'done'
  
  // Se l'agente corrente è questo e lo status è running
  if (currentAgent === agent.key && overallStatus === 'running') return 'running'
  
  // Se il run è completed, tutti gli agenti precedenti sono done
  if (overallStatus === 'completed') {
    if (entry) return 'done'
    return 'pending'
  }
  
  // Se l'agente è stato eseguito (ha un entry nel trace)
  if (entry) return 'done'
  
  // Se c'è un agent corrente e questo è dopo quello corrente -> waiting
  if (currentAgent && overallStatus === 'running') {
    const agentIdx = AGENTS.findIndex(a => a.key === agent.key)
    const currentIdx = AGENTS.findIndex(a => a.key === currentAgent)
    if (agentIdx > currentIdx) return 'waiting'
    if (agentIdx === currentIdx) return 'running'
  }
  
  // Usa il progress per determinare lo stato
  if (progress >= agent.minProgress && currentAgent === agent.key) return 'running'
  if (progress > agent.minProgress) return 'done'
  
  return 'pending'
}

const severityLabel = (value) => ({ high: 'ALTA', medium: 'MEDIA', low: 'BASSA' }[value] || value || 'N/D')

const emptyAssessment = {
  title: '',
  subject: '',
  class_name: '',
  learning_objective: '',
  questions: [],
  students: [],
  answer_matrix: [],
}

export default function App() {
  const [run, setRun] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [assessmentDraft, setAssessmentDraft] = useState(JSON.stringify(emptyAssessment, null, 2))
  const [polling, setPolling] = useState(false)
  const [tab, setTab] = useState('overview')
  const [form, setForm] = useState({
    subject: 'Matematica',
    class_name: '1A',
    learning_objective: 'Comprendere le frazioni equivalenti',
  })
  const [files, setFiles] = useState([])

  const trace = run?.trace || []
  const currentAgent = run?.current_agent || ''

  useEffect(() => {
    if (!polling || !run?.id) return undefined
    const timer = setInterval(async () => {
      try {
        const next = await api.getRun(run.id)
        setRun(next)
        if (next.status === 'completed' || next.status === 'failed') {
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
    if (run?.assessment) {
      setAssessmentDraft(JSON.stringify(run.assessment, null, 2))
    }
  }, [run?.assessment])

  const classSnapshot = run?.analysis?.class_snapshot || {}
  const primaryMisconception = run?.analysis?.primary_misconception || run?.analysis?.misconception_clusters?.[0] || null

  const startSample = async () => {
    setLoading(true)
    setError('')
    try {
      const created = await api.sampleRun()
      const state = await api.getRun(created.run_id)
      setRun(state)
      setAssessmentDraft(JSON.stringify(state.assessment || emptyAssessment, null, 2))
      setShowUpload(false)
      setShowReview(true)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  const confirmExtraction = async () => {
    setLoading(true)
    setError('')
    try {
      const parsed = JSON.parse(assessmentDraft)
      const updated = await api.reviewExtraction(run.id, parsed)
      const started = await api.analyzeRun(run.id)
      setRun({ ...updated, ...started })
      setActiveView('workflows')
      setPolling(true)
      setTab('dashboard')
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  const launchAnalysis = async () => {
    if (!run?.id) return
    setLoading(true)
    setError('')
    try {
      const started = await api.analyzeRun(run.id)
      setRun((current) => ({ ...current, ...started, status: started.status }))
      setActiveView('workflows')
      setPolling(true)
      setTab('dashboard')
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  const [showUpload, setShowUpload] = useState(false)
  const [showReview, setShowReview] = useState(false)
  const [activeView, setActiveView] = useState('workflows')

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
      const state = await api.getRun(created.run_id)
      setRun(state)
      setAssessmentDraft(JSON.stringify(state.assessment || emptyAssessment, null, 2))
      setShowUpload(false)
      setShowReview(true)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  const handleConfirmExtraction = async () => {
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

  const openUploadModal = () => setShowUpload(true)

  return (
    <div className="app-container">
      <aside className="sidebar">
        <div className="sidebar-brand">
          <div className="sidebar-icon">
            <span className="material-symbols-outlined">architecture</span>
          </div>
          <div>
            <h1 className="brand-title">Architect Toolset</h1>
            <p className="brand-subtitle">Motore IA per l'Istruzione</p>
          </div>
        </div>

        <nav className="sidebar-nav">
          <a className={`nav-item ${activeView === 'dashboard' ? 'active' : ''}`} href="#" onClick={() => setActiveView('dashboard')}>
            <span className="material-symbols-outlined">dashboard</span>
            <span>Dashboard</span>
          </a>
          <a className={`nav-item ${activeView === 'uploads' ? 'active' : ''}`} href="#" onClick={openUploadModal}>
            <span className="material-symbols-outlined">cloud_upload</span>
            <span>Caricamenti</span>
          </a>
          <a className={`nav-item ${activeView === 'workflows' ? 'active' : ''}`} href="#" onClick={() => setActiveView('workflows')}>
            <span className="material-symbols-outlined">hub</span>
            <span>Workflow Agenti</span>
          </a>
          <a className={`nav-item ${activeView === 'insights' ? 'active' : ''}`} href="#" onClick={() => setActiveView('insights')}>
            <span className="material-symbols-outlined">analytics</span>
            <span>Insight</span>
          </a>
        </nav>

        <div className="sidebar-bottom">
          {run?.source_files?.[0] && (
            <div className="current-file-card">
              <div className="current-file-header">
                <span className="material-symbols-outlined">description</span>
                <span className="current-file-name">{run.source_files[0]}</span>
              </div>
              {run?.status === 'running' || run?.status === 'pending' ? (
                <button className="analyzing-btn" disabled>
                  <span className="material-symbols-outlined spin">progress_activity</span>
                  {run?.status === 'running' ? 'Analisi in corso...' : 'In attesa'}
                </button>
              ) : run?.assessment && !run?.review?.final_report ? (
                <button className="analyzing-btn" onClick={() => setShowReview(true)}>
                  <span className="material-symbols-outlined">edit_note</span>
                  Conferma & Esegue
                </button>
              ) : run?.review?.final_report ? (
                <button className="analyzing-btn completed">
                  <span className="material-symbols-outlined filled">check_circle</span>
                  Analisi Completa
                </button>
              ) : null}
            </div>
          )}
          {run?.assessment && !run?.review?.final_report && (
            <div className="sidebar-actions">
              <button className="sidebar-action-btn" onClick={() => setShowReview(true)} disabled={loading}>
                Rivedi Estrazione
              </button>
              <button className="sidebar-action-btn primary" onClick={handleConfirmExtraction} disabled={loading}>
                {loading ? 'Esecuzione...' : 'Esegui Analisi'}
              </button>
            </div>
          )}
          {run?.review?.final_report && (
            <div className="sidebar-actions">
              <button className="sidebar-action-btn" onClick={exportMarkdown}>
                Esporta Report
              </button>
            </div>
          )}
          <a className="nav-item" href="#">
            <span className="material-symbols-outlined">settings</span>
            <span>Impostazioni</span>
          </a>
          <a className="nav-item" href="#">
            <span className="material-symbols-outlined">contact_support</span>
            <span>Supporto</span>
          </a>
        </div>
      </aside>

      <header className="topbar">
        <div className="topbar-left">
          <span className="topbar-title">Ciclo Feedback Aula</span>
          <div className="topbar-divider" />
          <div className="search-box">
            <span className="material-symbols-outlined">search</span>
            <input placeholder="Cerca insight..." type="text" />
          </div>
        </div>
        <div className="topbar-right">
          <div className="topbar-actions">
            <button className="icon-btn">
              <span className="material-symbols-outlined">notifications</span>
              <span className="notification-dot" />
            </button>
            <button className="icon-btn">
              <span className="material-symbols-outlined">help</span>
            </button>
          </div>
          <button className="new-analysis-btn" onClick={openUploadModal}>Nuova Analisi</button>
          <div className="user-avatar">
            <img src="https://lh3.googleusercontent.com/aida-public/AB6AXuB8LyEmUTknK4n4KmOZN2e0Jn6iCpZhEs9Hwr_XiPsHTjV-Ywe24CxXmay-5IvTC7RxBg0R0bx99_dAeO7oQh8R6bxXLsCTo7Z0pS6Txg0nybHx4yznx309FVkwM9-45KPdWNGG7dClMSRwuxn6RVIMyHedKkpvn6YZrPyL4WdXs934SRvAIUB_JhcWVJ1VOV0vHfTrMwfVUuWedD-CJKD_iCqkuj51sJ1cjKn6Y1zMmR4XgM7dzauXp1GOYaWznDiiZjZwQcwpS1p5" alt="User" />
          </div>
        </div>
      </header>

      {error ? <div className="error-banner">{error}</div> : null}

      <main className="main-content">
        {activeView === 'workflows' && (
          <>
            <div className="content-left">
              <div className="section-header">
                <h2>Workflow Multi-Agente</h2>
                <p>Agenti intelligenti collaborano in tempo reale per decodificare gli errori concettuali degli studenti e ottimizzare i cicli di feedback.</p>
              </div>
              <div className="agent-list">
                {AGENTS.map((agent, index) => {
                  const state = run ? agentStatusFromTrace(trace, agent, currentAgent, run.status, run.progress || 0) : 'pending'
                  return (
                    <div key={agent.key} className={`agent-card ${state}`}>
                      <div className="agent-icon">
                        {state === 'done' ? (
                          <span className="material-symbols-outlined filled">check_circle</span>
                        ) : state === 'running' ? (
                          <span className="material-symbols-outlined spin">settings_slow_motion</span>
                        ) : state === 'failed' ? (
                          <span className="material-symbols-outlined">error</span>
                        ) : (
                          <span className="material-symbols-outlined">hourglass_empty</span>
                        )}
                      </div>
                      <div className="agent-info">
                        <div className="agent-header">
                          <span className="agent-label">Agente {String(index + 1).padStart(2, '0')}</span>
                          <span className={`agent-status ${state}`}>
                            {state === 'done' ? 'COMPLETATO' : state === 'running' ? 'IN CORSO' : state === 'failed' ? 'FALLITO' : 'IN ATTESA'}
                          </span>
                        </div>
                        <h3>{agent.label}</h3>
                        <p>{agent.desc}</p>
                      </div>
                      {state === 'running' && <div className="agent-connector" />}
                    </div>
                  )
                })}
              </div>
            </div>
            <div className="content-right">
              <div className="snapshot-card">
                <div className="snapshot-header">
                  <h3>Snapshot Classe</h3>
                  <p>{run?.status === 'completed' ? 'Analisi Completa' : run?.status === 'running' ? 'Analisi in corso...' : 'Aggiornamenti live dall\'analisi'}</p>
                </div>
                <div className="stats-grid">
                  <div className="stat-item">
                    <span className="stat-label">Forti</span>
                    <div className="stat-value">
                      <span className="stat-number">{classSnapshot.strong_understanding ?? '--'}%</span>
                      <span className="stat-sub">forti</span>
                    </div>
                  </div>
                  <div className="stat-item tertiary">
                    <span className="stat-label">Superficiali</span>
                    <div className="stat-value">
                      <span className="stat-number">{classSnapshot.superficial_understanding ?? '--'}%</span>
                      <span className="stat-sub">ragionamento</span>
                    </div>
                  </div>
                  <div className="stat-item tertiary">
                    <span className="stat-label">Errore concettuale</span>
                    <div className="stat-value">
                      <span className="stat-number">{classSnapshot.misconception ?? '--'}%</span>
                      <span className="stat-sub">classe</span>
                    </div>
                  </div>
                  <div className="stat-item tertiary">
                    <span className="stat-label">Confusi</span>
                    <div className="stat-value">
                      <span className="stat-number">{classSnapshot.confused ?? '--'}%</span>
                      <span className="stat-sub">classe</span>
                    </div>
                  </div>
                </div>
                {primaryMisconception ? (
                  <div className="live-insight" style={{ marginTop: 16 }}>
                    <div className="live-insight-icon">
                      <span className="material-symbols-outlined">priority_high</span>
                    </div>
                    <div>
                      <p>
                        <span className="live-label">Errore concettuale principale:</span> {primaryMisconception.label || primaryMisconception.misconception}
                      </p>
                    </div>
                  </div>
                ) : null}
                {run?.status !== 'completed' ? (
                  <div className="insights-section">
                    <div className="insight-header">
                      <span>Aree di Difficoltà Chiave</span>
                      {run?.status === 'running' ? (
                        <div className="analyzing-badge">
                          <span className="material-symbols-outlined spin">progress_activity</span>
                          <span>Analisi</span>
                        </div>
                      ) : (
                        <span className="waiting-badge">IN ATTESA</span>
                      )}
                    </div>
                    <div className="skeleton-bars">
                      <div className="skeleton-bar" style={{ width: run?.status === 'running' ? '100%' : '30%' }} />
                      <div className="skeleton-bar" style={{ width: run?.status === 'running' ? '75%' : '25%' }} />
                      <div className="skeleton-bar" style={{ width: run?.status === 'running' ? '50%' : '20%' }} />
                    </div>
                  </div>
                ) : (
                  <div className="results-section">
                    <div className="insight-header">
                      <span>Aree di Difficoltà Chiave</span>
                    </div>
                    <div className="struggle-list">
                      {(run?.analysis?.misconception_clusters || []).slice(0, 3).map((cluster, i) => (
                        <div key={i} className="struggle-item">
                          <span className="struggle-label">{cluster.label}</span>
                          <span className="struggle-count">{cluster.students?.length || 0} studenti</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
                {run?.status !== 'completed' ? (
                  <div className="locked-section">
                    <div className="insight-header">
                      <span>Crescita Miglior Studente</span>
                      <span className="locked-badge">{run?.status === 'running' ? 'IN ATTESA' : 'BLOCCATO'}</span>
                    </div>
                    <div className="locked-content">
                      <span className="material-symbols-outlined">lock</span>
                      <p>I dati saranno compilati al termine dell'analisi.</p>
                    </div>
                  </div>
                ) : (
                  <div className="results-section">
                    <div className="insight-header">
                      <span>Gruppi Studenti</span>
                    </div>
                    <div className="groups-list">
                      {(run?.analysis?.student_groups || []).map((group, i) => (
                        <div key={i} className="group-item">
                          <span className="group-name">{group.group_name}</span>
                          <span className="group-students">{group.students_label || group.students?.join(', ') || 'nessuno studente in questo gruppo'}</span>
                          <span className="group-students">{group.main_issue}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
                {run?.analysis?.teacher_action_plan?.length > 0 && run?.status === 'completed' ? (
                  <div className="live-insight">
                    <div className="live-insight-icon">
                      <span className="material-symbols-outlined">lightbulb</span>
                    </div>
                    <div>
                      <p>
                        <span className="live-label">Azione:</span> {run.analysis.teacher_action_plan[0]?.title}
                      </p>
                    </div>
                  </div>
                ) : run?.status === 'running' ? (
                  <div className="live-insight">
                    <div className="live-insight-icon">
                      <span className="material-symbols-outlined">lightbulb</span>
                    </div>
                    <div>
                      <p>
                        <span className="live-label">Insight Live:</span> Elaborazione insight...
                      </p>
                    </div>
                  </div>
                ) : null}
                <div className="queue-section">
                  <div className="queue-header">
                    <div className="queue-icon">
                      <span className="material-symbols-outlined">timer</span>
                    </div>
                    <h4>Coda di Elaborazione</h4>
                  </div>
                  <div className="queue-bar">
                    <span>Avanzamento</span>
                    <span className="queue-percent">{run?.progress || 0}%</span>
                  </div>
                  <div className="progress-bar">
                    <div className="progress-fill" style={{ width: `${run?.progress || 0}%` }} />
                  </div>
                  <p className="queue-time">
                    {run?.status === 'completed' ? (
                      <>Analisi completa. <span>Pronto per revisione.</span></>
                    ) : run?.status === 'running' ? (
                      <>Esecuzione <span>{run.current_agent || 'Agente...'}</span>...</>
                    ) : (
                      <>Pronto per avviare l'analisi. Clicca <span>Conferma & Esegue</span> per iniziare.</>
                    )}
                  </p>
                </div>
              </div>
            </div>
          </>
        )}

        {activeView === 'dashboard' && (
          <div className="dashboard-view">
            <div className="section-header">
              <h2>Dashboard</h2>
              <p>{run?.assessment?.title || 'Nessuna valutazione caricata'}</p>
            </div>
            <div className="dashboard-grid">
              <div className="dashboard-card">
                <h3>Info Valutazione</h3>
                {run?.assessment ? (
                  <div className="info-list">
                    <div className="info-row"><span>Materia</span><span>{run.assessment.subject}</span></div>
                    <div className="info-row"><span>Classe</span><span>{run.assessment.class_name}</span></div>
                    <div className="info-row"><span>Obiettivo di apprendimento</span><span>{run.assessment.learning_objective}</span></div>
                    <div className="info-row"><span>Domande</span><span>{run.assessment.questions?.length || 0}</span></div>
                    <div className="info-row"><span>Studenti</span><span>{run.assessment.students?.length || 0}</span></div>
                  </div>
                ) : (
                  <p className="muted">Nessuna valutazione caricata. Carica un PDF o usa il sample.</p>
                )}
              </div>
              <div className="dashboard-card">
                <h3>Domande</h3>
                {run?.assessment?.questions?.length ? (
                  <div className="questions-list">
                    {run.assessment.questions.map((q, i) => (
                      <div key={i} className="question-item">
                        <span className="question-num">Q{q.index}</span>
                        <span className="question-text">{q.text}</span>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="muted">Nessuna domanda caricata.</p>
                )}
              </div>
            </div>
          </div>
        )}

        {activeView === 'insights' && (
          <div className="insights-view">
            <div className="section-header">
              <h2>Insight</h2>
              <p>{run?.status === 'completed' ? 'Risultati analisi da tutti gli agenti' : run?.status === 'running' ? 'Analisi in corso...' : 'Completa l\'analisi per vedere gli insight'}</p>
            </div>
            {run?.status === 'completed' ? (
              <div className="insights-grid">
                <div className="insight-card">
                  <h3>Riepilogo Domande</h3>
                  <div className="insight-list">
                    {run?.analysis?.question_summaries?.map((q, i) => (
                      <div key={i} className="insight-item">
                        <div className="insight-item-header">
                          <span>Domanda {q.question_index}</span>
                           <span className="accuracy-badge">{q.dominant_reasoning_type}</span>
                        </div>
                         <p>{q.diagnostic_note}</p>
                          <p className="affected">Errore dominante: {q.dominant_misconception || 'Nessuno'}</p>
                      </div>
                    ))}
                  </div>
                </div>
                <div className="insight-card">
                  <h3>Errori Concettuali</h3>
                  <div className="insight-list">
                    {run?.analysis?.misconception_clusters?.map((m, i) => (
                      <div key={i} className="insight-item">
                        <div className="insight-item-header">
                          <span>{m.label}</span>
                           <span className={`severity-badge ${m.severity}`}>{severityLabel(m.severity)}</span>
                        </div>
                        <p>{m.description}</p>
                         <p className="affected">Coinvolti: {m.students?.join(', ')}</p>
                      </div>
                    ))}
                  </div>
                </div>
                <div className="insight-card">
                  <h3>Piano d'Azione Insegnante</h3>
                  <div className="insight-list">
                    {run?.analysis?.teacher_action_plan?.map((a, i) => (
                      <div key={i} className="insight-item">
                        <div className="insight-item-header">
                          <span>{a.title}</span>
                          <span className="duration-badge">{a.duration_minutes} min</span>
                        </div>
                        <p>{a.rationale}</p>
                         <p className="target">Destinatari: {a.target_students?.join(', ')}</p>
                      </div>
                    ))}
                  </div>
                </div>
                <div className="insight-card">
                  <h3>Attività di Recupero</h3>
                  {run?.analysis?.recovery_activity ? (
                    <div className="recovery-content">
                      <p className="recovery-objective"><strong>Obiettivo:</strong> {run.analysis.recovery_activity.objective}</p>
                      <div className="levels-list">
                        {run.analysis.recovery_activity.levels?.map((level, i) => (
                          <div key={i} className="level-item">
                            <span className="level-label">{level.label}</span>
                            <span className="level-focus">{level.focus}</span>
                            <ul className="level-items">
                              {level.items?.map((item, j) => <li key={j}>{item}</li>)}
                            </ul>
                          </div>
                        ))}
                      </div>
                    </div>
                  ) : (
                    <p className="muted">Nessuna attività di recupero generata.</p>
                  )}
                </div>
                <div className="insight-card full">
                  <h3>Punteggi Studenti</h3>
                  <div className="scores-table">
                    <div className="scores-header">
                      <span>Studente</span>
                        <span>Profilo</span>
                      <span>Riepilogo</span>
                    </div>
                    {run?.analysis?.student_understanding_scores?.map((s, i) => (
                      <div key={i} className="scores-row">
                        <span>{s.student_name}</span>
                         <span className="score-value">{s.reasoning_profile_it || s.reasoning_profile}</span>
                        <span className="score-summary">{s.summary}</span>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            ) : (
              <div className="insights-placeholder">
                {run?.status === 'running' ? (
                  <div className="placeholder-content">
                    <span className="material-symbols-outlined spin" style={{ fontSize: 48 }}>progress_activity</span>
                    <p>Analisi in corso...</p>
                    <p className="muted">Attuale: {run?.current_agent}</p>
                  </div>
                ) : (
                  <div className="placeholder-content">
                    <span className="material-symbols-outlined" style={{ fontSize: 48, opacity: 0.3 }}>analytics</span>
                    <p>Nessun insight ancora</p>
                    <p className="muted">Carica una valutazione ed esegui l'analisi per vedere i risultati.</p>
                  </div>
                )}
              </div>
            )}
            {run?.review?.final_report && (
              <div className="export-section">
                <button className="export-btn" onClick={exportMarkdown}>
                  <span className="material-symbols-outlined">download</span>
                  Esporta come Markdown
                </button>
              </div>
            )}
          </div>
        )}
      </main>

      {showUpload && (
        <div className="modal-overlay" onClick={() => setShowUpload(false)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h2>Carica Valutazione</h2>
              <button className="modal-close" onClick={() => setShowUpload(false)}>
                <span className="material-symbols-outlined">close</span>
              </button>
            </div>
            <div className="sample-section">
              <button type="button" className="sample-btn" onClick={startSample} disabled={loading}>
                <span className="material-symbols-outlined">science</span>
                Prova Classe Sample (Demo)
              </button>
            </div>
            <form onSubmit={handleUpload}>
              <div className="modal-body">
                <label className="field">
                  <span>Materia</span>
                  <input value={form.subject} onChange={(e) => setForm((f) => ({ ...f, subject: e.target.value }))} />
                </label>
                <label className="field">
                  <span>Classe</span>
                  <input value={form.class_name} onChange={(e) => setForm((f) => ({ ...f, class_name: e.target.value }))} />
                </label>
                <label className="field">
                  <span>Obiettivo di apprendimento</span>
                  <textarea rows="2" value={form.learning_objective} onChange={(e) => setForm((f) => ({ ...f, learning_objective: e.target.value }))} />
                </label>
                <label className="file-drop">
                  <input type="file" accept="application/pdf" multiple onChange={(e) => setFiles(Array.from(e.target.files || []))} />
                  <span>{files.length ? `${files.length} PDF selezionati` : 'Trascina valutazione PDF qui o clicca per sfogliare'}</span>
                </label>
                {files.length > 0 && (
                  <div className="file-list">
                    {files.map((f, i) => (
                      <div key={i} className="file-item">
                        <span className="material-symbols-outlined">description</span>
                        <span>{f.name}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
              <div className="modal-footer">
                <button type="button" className="btn-secondary" onClick={() => setShowUpload(false)}>Annulla</button>
                <button type="submit" className="btn-primary" disabled={loading || !files.length}>
                  {loading ? 'Elaborazione...' : 'Carica & Estrai'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {showReview && (
        <div className="modal-overlay" onClick={() => setShowReview(false)}>
          <div className="modal modal-lg" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h2>Rivedi Estrazione</h2>
              <button className="modal-close" onClick={() => setShowReview(false)}>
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
              <p className="hint">Modifica domande, studenti o risposte se necessario.</p>
            </div>
            <div className="modal-footer">
              <button type="button" className="btn-secondary" onClick={() => setShowReview(false)}>Annulla</button>
              <button type="button" className="btn-primary" onClick={handleConfirmExtraction} disabled={loading}>Conferma & Esegui Analisi</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
