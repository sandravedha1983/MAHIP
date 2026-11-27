const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || 'https://mahip.onrender.comit ').replace(/\/$/, '');

function getAuthToken() {
  return localStorage.getItem('mahip_access_token');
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

  return fetch(`${API_BASE_URL}${path}`, {
    method,
    headers: requestHeaders,
    body: finalBody,
    credentials: 'include',
    signal: controller.signal,
  }).then(async (response) => {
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
      if (response.status === 401) {
        localStorage.removeItem('mahip_access_token');
        localStorage.removeItem('mahip_refresh_token');
      }
      const detail = payload?.detail || payload?.message || 'Request failed.';
      const message = Array.isArray(detail) ? detail.map((item) => item.msg || item).join(', ') : detail;
      throw new Error(message);
    }

    return payload;
  }).catch((error) => {
    if (error.name === 'AbortError') {
      throw new Error('The MAHIP API request timed out. Please try again.');
    }
    if (error instanceof TypeError) {
      throw new Error(`Could not reach the MAHIP API at ${API_BASE_URL}. Check that the backend is running and allows this frontend origin.`);
    }
    throw error;
  }).finally(() => clearTimeout(timeout));
}

export { API_BASE_URL };
