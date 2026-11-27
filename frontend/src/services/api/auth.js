import { apiRequest } from './client.js';
import { supabase } from '../supabase.js';

export function signup(payload) {
  return apiRequest('/auth/signup', {
    method: 'POST',
    body: payload,
    requireAuth: false,
  });
}

export function login(payload) {
  return apiRequest('/auth/login', {
    method: 'POST',
    body: payload,
    requireAuth: false,
  });
}

export async function signInWithGoogle(role = 'patient') {
  if (!supabase) throw new Error('Google sign-in is not configured for this deployment.');
  const redirectTo = `${window.location.origin}/auth/callback?role=${encodeURIComponent(role)}`;
  const { error } = await supabase.auth.signInWithOAuth({
    provider: 'google',
    options: { redirectTo, queryParams: { access_type: 'offline', prompt: 'select_account' } },
  });
  if (error) throw error;
}

export async function completeGoogleSession(role = 'patient') {
  if (!supabase) throw new Error('Google sign-in is not configured for this deployment.');
  const code = new URLSearchParams(window.location.search).get('code');
  if (code) {
    const { error } = await supabase.auth.exchangeCodeForSession(code);
    if (error) throw error;
  }
  const { data, error } = await supabase.auth.getSession();
  if (error) throw error;
  if (!data.session) throw new Error('Google sign-in did not return an active session.');
  localStorage.setItem('mahip_access_token', data.session.access_token);
  localStorage.setItem('mahip_refresh_token', data.session.refresh_token || '');
  const response = await apiRequest('/auth/oauth/complete', {
    method: 'POST', body: { role }, requireAuth: true,
  });
  return { ...response, refresh_token: data.session.refresh_token || response.refresh_token };
}

export async function signOutGoogle() {
  if (supabase) await supabase.auth.signOut();
}
