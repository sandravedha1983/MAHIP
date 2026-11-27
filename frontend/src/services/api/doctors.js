import { apiRequest } from './client.js';

export function listDoctors(specialization) {
  const query = specialization ? `?specialization=${encodeURIComponent(specialization)}` : '';
  return apiRequest(`/doctors${query}`, {
    method: 'GET',
    requireAuth: true,
  });
}

export function getMyDoctorProfile() {
  return apiRequest('/doctors/me', {
    method: 'GET',
    requireAuth: true,
  });
}

export function createDoctorApplication(payload) {
  return apiRequest('/doctors', {
    method: 'POST',
    body: payload,
    requireAuth: true,
  });
}
