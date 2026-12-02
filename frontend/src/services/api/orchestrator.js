import { apiRequest } from './client.js';

export function getAnalysisJob(jobId) {
  return apiRequest(`/analysis-jobs/${jobId}`, { requireAuth: true });
}

export function analyzeOrchestrator(payload) {
  return apiRequest('/orchestrator/analyze', {
    method: 'POST',
    body: payload,
    requireAuth: true,
  });
}
