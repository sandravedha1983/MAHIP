import { supabase } from '../supabase.js';

const configuredBaseUrl = import.meta.env.VITE_API_BASE_URL || 'https://mahip.onrender.com';
const API_BASE_URL = configuredBaseUrl.trim().replace(/\/$/, '');

export class ApiError extends Error {
  constructor(message, { status, payload, url } = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.payload = payload;
    this.url = url;
  }
}

function getAuthToken() {
  return localStorage.getItem('mahip_access_token');
}

async function refreshAuthToken() {
  const refreshToken = localStorage.getItem('mahip_refresh_token');
  if (!supabase || !refreshToken) return null;

  const { data, error } = await supabase.auth.refreshSession({ refresh_token: refreshToken });
  if (error || !data.session) return null;

  localStorage.setItem('mahip_access_token', data.session.access_token);
  localStorage.setItem('mahip_refresh_token', data.session.refresh_token || refreshToken);
  return data.session.access_token;
}

export function apiRequest(path, options = {}) {
  const { method = 'GET', body, headers = {}, isMultipart = false, requireAuth = false, timeoutMs = 30000 } = options;

  const requestHeaders = { ...headers };

  if (!isMultipart) {
    requestHeaders['Content-Type'] = requestHeaders['Content-Type'] || 'application/json';
  }

  if (requireAuth || getAuthToken()) {
    const token = getAuthToken();
    if (token) {
      requestHeaders.Authorization = `Bearer ${token}`;
    }
  }

  const finalBody = body instanceof FormData ? body : body ? JSON.stringify(body) : undefined;

  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), timeoutMs);

  const url = `${API_BASE_URL}${path.startsWith('/') ? path : `/${path}`}`;

  const request = (token) => fetch(url, {
    method,
    headers: token ? { ...requestHeaders, Authorization: `Bearer ${token}` } : requestHeaders,
    body: finalBody,
    credentials: 'include',
    signal: controller.signal,
  });

  return request(getAuthToken()).then(async (initialResponse) => {
    let response = initialResponse;
    if (response.status === 401 && requireAuth) {
      const refreshedToken = await refreshAuthToken();
      if (refreshedToken) response = await request(refreshedToken);
      else {
        localStorage.removeItem('mahip_access_token');
        localStorage.removeItem('mahip_refresh_token');
      }
    }
    const text = await response.text();
    let payload = null;
    if (text) {
      try {
        payload = JSON.parse(text);
      } catch {
        payload = { detail: text };
      }
    }

    if (!response.ok) {
      const detail = payload?.detail || payload?.message || 'Request failed.';
      const message = Array.isArray(detail)
        ? detail.map((item) => item.msg || item).join(', ')
        : (typeof detail === 'object' ? detail.message || 'Request failed.' : detail);
      throw new ApiError(message, { status: response.status, payload, url });
    }

    return payload;
  }).catch((error) => {
    if (error.name === 'AbortError') {
      throw new ApiError('The MAHIP API request timed out. Please try again.', { url });
    }
    if (error instanceof TypeError) {
      throw new ApiError(`Could not reach the MAHIP API at ${API_BASE_URL}. Check that the backend is running and allows this frontend origin.`, { url });
    }
    throw error;
  }).finally(() => clearTimeout(timeout));
}

export { API_BASE_URL };
