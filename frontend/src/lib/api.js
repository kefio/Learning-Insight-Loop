const API_BASE = import.meta.env.VITE_API_BASE || ''

async function request(path, options = {}) {
  const response = await fetch(`${API_BASE}${path}`, options)
  if (!response.ok) {
    const text = await response.text()
    throw new Error(text || `HTTP ${response.status}`)
  }
  const contentType = response.headers.get('content-type') || ''
  if (contentType.includes('application/json')) {
    return response.json()
  }
  return response.text()
}

export const api = {
  createRun: (formData) =>
    request('/api/runs', {
      method: 'POST',
      body: formData,
    }),
  getRun: (id) => request(`/api/runs/${id}`),
  reviewExtraction: (id, assessment) =>
    request(`/api/runs/${id}/review-extraction`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ assessment }),
    }),
  analyzeRun: (id) => request(`/api/runs/${id}/analyze`, { method: 'POST' }),
  getResults: (id) => request(`/api/runs/${id}/results`),
  exportMarkdown: (id) => request(`/api/runs/${id}/export.md`),
  sampleRun: () => request('/api/dev/sample-run', { method: 'POST' }),
  sampleRunFixture: () => request('/api/dev/sample-run-fixture', { method: 'POST' }),
}
