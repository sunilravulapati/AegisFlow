const API_BASE = import.meta.env.VITE_API_BASE_URL || '';

async function request(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: {
      'Content-Type': 'application/json',
      ...(options.headers || {}),
    },
    ...options,
  });

  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const err = await res.json();
      if (err?.detail) detail = err.detail;
    } catch {
      // ignore parse failure
    }
    throw new Error(detail);
  }

  return res.json();
}

export function fetchHealth() {
  return request('/api/health');
}

export function fetchScenarios() {
  return request('/api/scenarios');
}

export function runAgent(payload) {
  return request('/api/run', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function runAgentStream(payload, onEvent) {
  const res = await fetch(`${API_BASE}/api/run/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });

  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const err = await res.json();
      if (err?.detail) detail = err.detail;
    } catch {
      // ignore
    }
    throw new Error(detail);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let finalResult = null;

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    const frames = buffer.split('\n\n');
    buffer = frames.pop() || '';

    for (const frame of frames) {
      const line = frame
        .split('\n')
        .find((l) => l.startsWith('data: '));
      if (!line) continue;
      const evt = JSON.parse(line.slice(6));
      if (evt.type === 'error') {
        throw new Error(evt.detail || 'Execution failed');
      }
      if (evt.type === 'complete') {
        finalResult = evt.result;
      }
      if (onEvent) {
        onEvent(evt);
      }
    }
  }

  if (!finalResult) {
    throw new Error('Stream ended without a final run result.');
  }
  return finalResult;
}

export function fetchRuns(limit = 20) {
  return request(`/api/runs?limit=${encodeURIComponent(limit)}`);
}

export function fetchRun(runId) {
  return request(`/api/runs/${encodeURIComponent(runId)}`);
}

export function resolveAudit(approvalId, decision, note = '') {
  return request(`/api/audit/${approvalId}/resolve`, {
    method: 'POST',
    body: JSON.stringify({ decision, note: note || null }),
  });
}

export function fetchLogs() {
  return request('/api/logs');
}

export function fetchRegistry() {
  return request('/api/registry');
}

export function createRegistryItem(payload) {
  return request('/api/registry', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function updateRegistryItem(itemId, payload) {
  return request(`/api/registry/${encodeURIComponent(itemId)}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

export function deleteRegistryItem(itemId) {
  return request(`/api/registry/${encodeURIComponent(itemId)}`, {
    method: 'DELETE',
  });
}

export function fetchLatestBenchmark() {
  return request('/api/benchmarks/latest');
}

export function fetchBenchmarkList() {
  return request('/api/benchmarks/list');
}

export function fetchBenchmarkByFile(filename) {
  return request(`/api/benchmarks/${encodeURIComponent(filename)}`);
}
