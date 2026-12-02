import { apiRequest } from './client.js';

export function uploadImage({ patientId, consultationId, file }) {
  const formData = new FormData();
  formData.append('patient_id', patientId);
  formData.append('file', file);
  if (consultationId) formData.append('consultation_id', consultationId);

  return apiRequest('/images/upload', {
    method: 'POST',
    body: formData,
    isMultipart: true,
    requireAuth: true,
  });
}

export function analyzeImage(imageId) {
  return apiRequest(`/images/${imageId}/analyze`, {
    method: 'POST',
    requireAuth: true,
  });
}

export function getImage(imageId) {
  return apiRequest(`/images/${imageId}`, { requireAuth: true });
}
