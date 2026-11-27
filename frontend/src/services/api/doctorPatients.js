import { apiRequest } from './client.js';

export function listDoctorPatients(search = '', patientType = '') {
  const params = new URLSearchParams();
  if (search) params.set('search', search);
  if (patientType) params.set('patient_type', patientType);
  const suffix = params.toString() ? `?${params.toString()}` : '';
  return apiRequest(`/doctor-patients${suffix}`, { requireAuth: true });
}

export function createWalkInPatient(payload) {
  return apiRequest('/doctor-patients', { method: 'POST', body: payload, requireAuth: true });
}

export function linkRegisteredPatient(patientId, consentNote = '') {
  return apiRequest('/doctor-patients/link', {
    method: 'POST', body: { patient_id: patientId, consent_note: consentNote || null }, requireAuth: true,
  });
}

export function getPatientHistory(patientId) {
  return apiRequest(`/doctor-patients/${patientId}/history`, { requireAuth: true });
}

export function createConsultation(patientId, payload) {
  return apiRequest(`/doctor-patients/${patientId}/consultations`, {
    method: 'POST', body: payload, requireAuth: true,
  });
}
