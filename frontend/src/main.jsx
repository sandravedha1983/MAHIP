import React from 'react';
import { createRoot } from 'react-dom/client';
import {
  BrowserRouter,
  Link,
  NavLink,
  Navigate,
  Route,
  Routes,
  useSearchParams,
  useNavigate,
  useParams,
} from 'react-router-dom';
import {
  Activity,
  ArrowRight,
  Bot,
  BriefcaseMedical,
  CalendarDays,
  CircleAlert,
  FileText,
  HeartPulse,
  ImageIcon,
  LayoutDashboard,
  LoaderCircle,
  LogOut,
  Search,
  Settings,
  ShieldCheck,
  Stethoscope,
  UserCircle2,
  Users,
} from 'lucide-react';
import './styles.css';
import { completeGoogleSession, login, signInWithGoogle, signOutGoogle, signup } from './services/api/auth.js';
import { createPatient, getMyPatient, getPatient } from './services/api/patients.js';
import { createDoctorApplication, getMyDoctorProfile, listDoctors } from './services/api/doctors.js';
import {
  createAppointment,
  getPatientAppointments,
  getDoctorAppointments,
  updateAppointmentStatus,
} from './services/api/appointments.js';
import { uploadReport, analyzeReport, getReport } from './services/api/reports.js';
import { uploadImage, analyzeImage, getImage } from './services/api/images.js';
import { createCase, getCase } from './services/api/cases.js';
import { searchKnowledge } from './services/api/rag.js';
import { analyzeOrchestrator, getAnalysisJob } from './services/api/orchestrator.js';
import { getAgentLogs } from './services/api/agentLogs.js';
import { createConsultation, createWalkInPatient, getPatientHistory, listDoctorPatients } from './services/api/doctorPatients.js';
import { supabase } from './services/supabase.js';
import { apiRequest } from './services/api/client.js';

import heroBackground from './assets/ChatGPT Image Sep 30, 2026, 05_57_23 PM.png';
import clinicalScene from './assets/XsgbuzELTYXu3hPYXU6bNFEaJ1A1uutkK6oIgVPQtG1dez97fr10YORn6An-wWqc1VrY9BWIsYu0WR3pDTHNmVHeYr4vBZl-vPDvyXxMw-ZeIMZHiLM2rk9waETC5RTIuQ3vvjH1nY6zgVRuomwrjSVg2wPGDT8J2N_RXu_qQRobFfm-OG6Nxi96t8mnVXxX.jpg';
import stethoscopeFrame from './assets/2dD5Le378VIxS4GYUilWk_6Vf8DDn3JTqPnftd0FPxtKMT0DfBnjY8fi-UwFn7XOdwc1pjh9Ivj85T7uywo6d7a-u3toLw0oavlQj77xCEbL1vhzo1dU3aQvBdHkn2chzoTFecLjtI_X1rc_xQrnkqbRqnrtrzmkv-1FDAyjwYFi07RxBWPcN5WhR4HHmaob.jpg';

const STORAGE_KEYS = {
  accessToken: 'mahip_access_token',
  refreshToken: 'mahip_refresh_token',
  userId: 'mahip_user_id',
  role: 'mahip_role',
  patientId: 'mahip_patient_id',
  entries: 'mahip_app_entries',
};

const emptyEntries = { reports: [], images: [], cases: [], appointments: [], logs: [], knowledge: [] };

const wait = (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds));

async function waitForAnalysis(loadRecord, id, type, jobId, timeoutMs = 180000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (jobId) {
      const job = await getAnalysisJob(jobId);
      if (job.status === 'failed') {
        const record = await loadRecord(id);
        const error = new Error(record.analysis_result?.message || `${type} analysis failed after retries.`);
        error.analysisRecord = record;
        throw error;
      }
    }
    const record = await loadRecord(id);
    if (record.analysis_status === 'completed') return record;
    if (record.analysis_status === 'failed') {
      const error = new Error(record.analysis_result?.message || `${type} analysis failed.`);
      error.analysisRecord = record;
      throw error;
    }
    await wait(1000);
  }
  const error = new Error(`${type} analysis is still processing. Reopen the record to check its status.`);
  error.analysisRecord = await loadRecord(id);
  throw error;
}

async function waitForCase(caseId, jobId, timeoutMs = 180000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (jobId) {
      const job = await getAnalysisJob(jobId);
      if (job.status === 'failed') {
        const error = new Error('Clinical analysis failed after its retry limit. Open the case for details.');
        error.caseRecord = await getCase(caseId);
        throw error;
      }
    }
    const record = await getCase(caseId);
    if (record.status !== 'processing') return record;
    await wait(1000);
  }
  const error = new Error('Clinical analysis is still processing. Open the case history to check its status.');
  error.caseRecord = await getCase(caseId);
  throw error;
}

function normalizeRole(role) {
  const value = String(role || '').toLowerCase();
  if (value === 'admin') return 'admin';
  if (value === 'doctor') return 'doctor';
  return 'patient';
}

function getStoredSession() {
  return {
    accessToken: localStorage.getItem(STORAGE_KEYS.accessToken) || '',
    refreshToken: localStorage.getItem(STORAGE_KEYS.refreshToken) || '',
    userId: localStorage.getItem(STORAGE_KEYS.userId) || '',
    role: normalizeRole(localStorage.getItem(STORAGE_KEYS.role)),
    patientId: localStorage.getItem(STORAGE_KEYS.patientId) || '',
  };
}

function loadEntries() {
  const raw = localStorage.getItem(STORAGE_KEYS.entries);
  if (!raw) return emptyEntries;
  try {
    return { ...emptyEntries, ...JSON.parse(raw) };
  } catch {
    return emptyEntries;
  }
}

const AuthContext = React.createContext(null);
const EntriesContext = React.createContext(null);


function AuthProvider({ children }) {
  const [sessionState, setSessionState] = React.useState(getStoredSession);
  const sessionRef = React.useRef(sessionState);

  const setSession = React.useCallback((nextSession) => {
    const next =
      typeof nextSession === 'function'
        ? nextSession(sessionRef.current)
        : nextSession;

    // Keep the latest session available immediately.
    sessionRef.current = next;

    // Save credentials synchronously before protected API requests.
    if (next.accessToken) {
      localStorage.setItem(STORAGE_KEYS.accessToken, next.accessToken);
      localStorage.setItem(STORAGE_KEYS.refreshToken, next.refreshToken || '');
      localStorage.setItem(STORAGE_KEYS.userId, next.userId || '');
      localStorage.setItem(STORAGE_KEYS.role, normalizeRole(next.role));

      if (next.patientId) {
        localStorage.setItem(STORAGE_KEYS.patientId, next.patientId);
      } else {
        localStorage.removeItem(STORAGE_KEYS.patientId);
      }
    } else {
      localStorage.removeItem(STORAGE_KEYS.accessToken);
      localStorage.removeItem(STORAGE_KEYS.refreshToken);
      localStorage.removeItem(STORAGE_KEYS.userId);
      localStorage.removeItem(STORAGE_KEYS.role);
      localStorage.removeItem(STORAGE_KEYS.patientId);
    }

    setSessionState(next);
  }, []);

  React.useEffect(() => {
    if (!supabase) return undefined;

    const { data } = supabase.auth.onAuthStateChange(
      (_event, authSession) => {
        if (!authSession) return;

        setSession((current) => ({
          ...current,
          accessToken: authSession.access_token,
          refreshToken:
            authSession.refresh_token || current.refreshToken,
        }));
      }
    );

    return () => data.subscription.unsubscribe();
  }, [setSession]);

  const value = React.useMemo(() => ({
    session: sessionState,
    setSession,
    isAuthenticated: Boolean(sessionState.accessToken),
    logout: () => {
      signOutGoogle().catch(() => {});
      setSession({
        accessToken: '',
        refreshToken: '',
        userId: '',
        role: 'patient',
        patientId: '',
      });
    },
  }), [sessionState, setSession]);

  return (
    <AuthContext.Provider value={value}>
      {children}
    </AuthContext.Provider>
  );
}

function EntriesProvider({ children }) {
  const [entries, setEntries] = React.useState(loadEntries);

  const updateEntries = React.useCallback((key, updater) => {
    setEntries((current) => ({
      ...current,
      [key]: typeof updater === 'function' ? updater(current[key] || []) : updater,
    }));
  }, []);

  const addEntry = React.useCallback((key, entry) => {
    updateEntries(key, (current) => [entry, ...current.filter((item) => item.id !== entry.id)]);
  }, [updateEntries]);

  React.useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEYS.entries, JSON.stringify(entries));
    } catch {
      // Local cache is best effort; backend records remain authoritative.
    }
  }, [entries]);

  const value = React.useMemo(() => ({ entries, addEntry, updateEntries }), [entries, addEntry, updateEntries]);
  return <EntriesContext.Provider value={value}>{children}</EntriesContext.Provider>;
}

function useEntries() {
  const context = React.useContext(EntriesContext);
  if (!context) throw new Error('useEntries must be used within EntriesProvider.');
  return context;
}

function useAuth() {
  const context = React.useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used within AuthProvider.');
  return context;
}

function ProtectedRoute({ children }) {
  const { isAuthenticated } = useAuth();
  return isAuthenticated ? children : <Navigate to="/login" replace />;
}

function PublicOnlyRoute({ children }) {
  const { isAuthenticated } = useAuth();
  return isAuthenticated ? <Navigate to="/dashboard" replace /> : children;
}

function PatientOnlyRoute({ children }) {
  const { session } = useAuth();
  const role = normalizeRole(session.role);
  return role === 'patient' || role === 'admin' ? children : <Navigate to="/dashboard" replace />;
}

function DoctorOnlyRoute({ children }) {
  const { session } = useAuth();
  const role = normalizeRole(session.role);
  return role === 'doctor' || role === 'admin' ? children : <Navigate to="/dashboard" replace />;
}

function AdminOnlyRoute({ children }) {
  const { session } = useAuth();
  return normalizeRole(session.role) === 'admin' ? children : <Navigate to="/dashboard" replace />;
}

function RoleDashboardRoute() {
  const { session } = useAuth();
  return normalizeRole(session.role) === 'admin' ? <Navigate to="/admin" replace /> : <DashboardPage />;
}

function AdminPortal() {
  const { isAuthenticated, session, logout } = useAuth();
  if (!isAuthenticated) return <AdminLoginPage />;
  if (normalizeRole(session.role) !== 'admin') {
    return (
      <div className="auth-shell auth-shell-medical">
        <section className="auth-card auth-card-medical" role="alert">
          <h2>Admin access required</h2>
          <p>This account is not authorized to open the administration portal.</p>
          <button className="btn btn-primary btn-block" type="button" onClick={logout}>Sign out</button>
        </section>
      </div>
    );
  }
  return (
    <div className="admin-portal-shell">
      <header className="admin-portal-header">
        <div className="brand-block">
          <div className="brand-mark"><ShieldCheck size={18} /></div>
          <div>
            <strong>MAHIP Admin</strong>
            <small>Platform administration</small>
          </div>
        </div>
        <div className="admin-portal-account">
          <span>{session.userId || 'Administrator'}</span>
          <button className="btn btn-ghost" type="button" onClick={logout}>
            <LogOut size={16} />
            Logout
          </button>
        </div>
      </header>
      <main className="admin-portal-content"><AdminPage /></main>
    </div>
  );
}

function LandingPage() {
  return (
    <main className="landing-shell" id="home">
      <header className="landing-header">
        <div className="brand-row"><div className="brand-mark"><HeartPulse size={18} /></div><strong>MAHIP</strong></div>
        <nav className="landing-nav"><a href="#features">Features</a><a href="#about">About</a><Link to="/login">Login</Link></nav>
        <Link to="/login" className="btn btn-primary">Get started <ArrowRight size={16} /></Link>
      </header>
      <section className="hero hero-surface">
        <div className="hero-copy">
          <p className="eyebrow">Healthcare decision support</p>
          <h1>Multi-Agent Healthcare Intelligence Platform</h1>
          <p className="lead">Bring patient context, medical reports, X-rays, and clinical knowledge into one connected workflow.</p>
          <Link to="/login" className="btn btn-primary">Sign in to MAHIP <ArrowRight size={16} /></Link>
        </div>
      </section>
      <section id="features" className="feature-section"><h2>Connected clinical workflows</h2><p>Patient records · Medical reports · X-ray analysis · AI-assisted decision support</p></section>
      <section id="about" className="safety-section"><div className="safety-box"><ShieldCheck size={22} /><p>AI-generated observations support clinical review and are not confirmed diagnoses.</p></div></section>
    </main>
  );
}

function LoginPage() {
  const navigate = useNavigate();
  const { setSession } = useAuth();
  const [form, setForm] = React.useState({ email: '', password: '' });
  const [error, setError] = React.useState('');
  const [submitting, setSubmitting] = React.useState(false);
  const [googleLoading, setGoogleLoading] = React.useState(false);
  const [googleRole, setGoogleRole] = React.useState('patient');

  async function handleGoogle() {
    setGoogleLoading(true); setError('');
    try { await signInWithGoogle(googleRole); } catch (err) { setError(err.message || 'Unable to start Google sign-in.'); setGoogleLoading(false); }
  }

  async function handleSubmit(e) {
    e.preventDefault();
    setError('');
    setSubmitting(true);

    try {
      const response = await login(form);
      setSession({
        accessToken: response.access_token || '',
        refreshToken: response.refresh_token || '',
        userId: response.user_id || '',
        role: normalizeRole(response.role),
        patientId: localStorage.getItem(STORAGE_KEYS.patientId) || '',
      });
      navigate('/dashboard');
    } catch (err) {
      setError(err.message || 'Unable to sign in.');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="auth-shell auth-shell-medical" style={{ backgroundImage: `url(${heroBackground})` }}>
      <img className="stethoscope-frame" src={stethoscopeFrame} alt="" aria-hidden="true" />

      <div className="auth-card auth-card-medical">
        <div className="auth-header">
          <div className="brand-mark"><HeartPulse size={18} /></div>
          <div>
            <h2>Welcome back</h2>
            <p>Sign in to your MAHIP workspace</p>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="form-stack">
          <label>
            <span>Email</span>
            <input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} placeholder="you@mahip.health" required />
          </label>
          <label>
            <span>Password</span>
            <input type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} placeholder="••••••••" required />
          </label>

          {error && <div className="notice error">{error}</div>}

          <button className="btn btn-primary btn-block" type="submit" disabled={submitting}>
            {submitting ? <><LoaderCircle className="spinner" size={16} /> Signing in...</> : 'Login'}
          </button>
          <div className="auth-divider"><span>OR</span></div>
          <label><span>Google account type</span><select value={googleRole} onChange={(e) => setGoogleRole(e.target.value)}><option value="patient">Patient</option><option value="doctor">Doctor</option></select></label>
          <button className="btn btn-secondary btn-block" type="button" onClick={handleGoogle} disabled={googleLoading}>{googleLoading ? 'Connecting to Google...' : 'Continue with Google'}</button>

          <div className="auth-footer">
            <a href="#">Forgot password</a>
            <Link to="/signup">Signup</Link>
          </div>
        </form>
      </div>
    </div>
  );
}

function AdminLoginPage() {
  const navigate = useNavigate();
  const { setSession } = useAuth();
  const [form, setForm] = React.useState({ email: '', password: '' });
  const [error, setError] = React.useState('');
  const [submitting, setSubmitting] = React.useState(false);

  async function handleSubmit(event) {
    event.preventDefault();
    setError('');
    setSubmitting(true);

    try {
      const response = await login(form);
      if (normalizeRole(response.role) !== 'admin') {
        setError('This account does not have administrator access.');
        return;
      }

      setSession({
        accessToken: response.access_token || '',
        refreshToken: response.refresh_token || '',
        userId: response.user_id || '',
        role: 'admin',
        patientId: '',
      });
      navigate('/admin', { replace: true });
    } catch (err) {
      setError(err.message || 'Unable to sign in to the admin portal.');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="auth-shell auth-shell-medical" style={{ backgroundImage: `url(${heroBackground})` }}>
      <img className="stethoscope-frame" src={stethoscopeFrame} alt="" aria-hidden="true" />
      <section className="auth-card auth-card-medical admin-login-card">
        <div className="auth-header">
          <div className="brand-mark"><ShieldCheck size={18} /></div>
          <div>
            <h2>Administrator sign in</h2>
            <p>Restricted access to MAHIP platform administration.</p>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="form-stack">
          <label>
            <span>Admin email</span>
            <input
              type="email"
              autoComplete="username"
              value={form.email}
              onChange={(event) => setForm({ ...form, email: event.target.value })}
              required
            />
          </label>
          <label>
            <span>Password</span>
            <input
              type="password"
              autoComplete="current-password"
              value={form.password}
              onChange={(event) => setForm({ ...form, password: event.target.value })}
              required
            />
          </label>
          {error && <div className="notice error" role="alert">{error}</div>}
          <button className="btn btn-primary btn-block" type="submit" disabled={submitting}>
            {submitting ? <><LoaderCircle className="spinner" size={16} /> Verifying admin...</> : 'Sign in to admin'}
          </button>
          <div className="auth-footer">
            <span>Admin accounts only</span>
            <Link to="/">Back to MAHIP</Link>
          </div>
        </form>
      </section>
    </div>
  );
}

function SignupPage() {
  const navigate = useNavigate();
  const { setSession } = useAuth();
  const [form, setForm] = React.useState({ full_name: '', email: '', password: '', confirm_password: '', role: 'patient' });
  const [error, setError] = React.useState('');
  const [submitting, setSubmitting] = React.useState(false);
  const [googleLoading, setGoogleLoading] = React.useState(false);

  async function handleGoogle() {
    setGoogleLoading(true); setError('');
    try { await signInWithGoogle(form.role); } catch (err) { setError(err.message || 'Unable to start Google sign-in.'); setGoogleLoading(false); }
  }

  async function handleSubmit(e) {
    e.preventDefault();
    if (form.password !== form.confirm_password) {
      setError('Passwords do not match.');
      return;
    }

    try {
      setSubmitting(true);
      setError('');
      const response = await signup({
        full_name: form.full_name,
        email: form.email,
        password: form.password,
        role: form.role,
      });

      setSession({
        accessToken: response.access_token || '',
        refreshToken: response.refresh_token || '',
        userId: response.user_id || '',
        role: normalizeRole(response.role || form.role),
        patientId: localStorage.getItem(STORAGE_KEYS.patientId) || '',
      });
      navigate('/dashboard');
    } catch (err) {
      setError(err.message || 'Unable to create your account.');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="auth-shell auth-shell-medical auth-shell-signup" style={{ backgroundImage: `url(${heroBackground})` }}>
      <img className="stethoscope-frame stethoscope-frame-signup" src={stethoscopeFrame} alt="" aria-hidden="true" />

      <div className="auth-card auth-card-medical">
        <div className="auth-header">
          <div className="brand-mark"><HeartPulse size={18} /></div>
          <div>
            <h2>Create your account</h2>
            <p>Join the MAHIP healthcare workflow</p>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="form-stack">
          <label>
            <span>Name</span>
            <input type="text" value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} placeholder="Alex Morgan" required />
          </label>
          <label>
            <span>Email</span>
            <input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} placeholder="you@mahip.health" required />
          </label>
          <label>
            <span>Role</span>
            <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
              <option value="patient">Patient</option>
              <option value="doctor">Doctor</option>
            </select>
          </label>
          <p className="muted">Admin accounts are provisioned by a system administrator.</p>
          <label>
            <span>Password</span>
            <input type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} minLength={8} required />
          </label>
          <label>
            <span>Confirm password</span>
            <input type="password" value={form.confirm_password} onChange={(e) => setForm({ ...form, confirm_password: e.target.value })} required />
          </label>

          {error && <div className="notice error">{error}</div>}

          <button className="btn btn-primary btn-block" type="submit" disabled={submitting}>
            {submitting ? <><LoaderCircle className="spinner" size={16} /> Creating account...</> : 'Signup'}
          </button>
          <div className="auth-divider"><span>OR</span></div>
          <button className="btn btn-secondary btn-block" type="button" onClick={handleGoogle} disabled={googleLoading}>{googleLoading ? 'Connecting to Google...' : 'Continue with Google'}</button>

          <div className="auth-footer">
            <span>Already have an account?</span>
            <Link to="/login">Login</Link>
          </div>
        </form>
      </div>
    </div>
  );
}

function AuthCallbackPage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const { setSession } = useAuth();
  const [error, setError] = React.useState('');

  React.useEffect(() => {
    let active = true;
    async function restore() {
      try {
        const requestedRole = searchParams.get('role') === 'doctor' ? 'doctor' : 'patient';
        const response = await completeGoogleSession(requestedRole);
        if (!active) return;
        setSession({
          accessToken: response.access_token || '',
          refreshToken: response.refresh_token || '',
          userId: response.user_id || '',
          role: normalizeRole(response.role),
          patientId: localStorage.getItem(STORAGE_KEYS.patientId) || '',
        });
        navigate('/dashboard', { replace: true });
      } catch (err) {
        if (active) setError(err.message || 'Google sign-in could not be completed.');
      }
    }
    restore();
    return () => { active = false; };
  }, [navigate, searchParams, setSession]);

  return <div className="auth-shell auth-shell-medical"><section className="auth-card auth-card-medical"><div className="auth-header"><div className="brand-mark"><HeartPulse size={18} /></div><div><h2>Completing sign-in</h2><p>Restoring your secure MAHIP session.</p></div></div>{error ? <><div className="notice error">{error}</div><Link to="/login" className="btn btn-primary btn-block">Return to login</Link></> : <LoaderCircle className="spinner large" size={30} />}</section></div>;
}

function AppLayout() {
  const { session, logout } = useAuth();
  const role = normalizeRole(session.role);
  const navItems = role === 'doctor'
    ? [
        { to: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
        { to: '/profile', label: 'My Profile', icon: UserCircle2 },
        { to: '/patients', label: 'Patients', icon: Users },
        { to: '/doctor/patients/new', label: 'Add patient', icon: UserCircle2 },
        { to: '/appointments', label: 'Appointments', icon: CalendarDays },
        { to: '/reports', label: 'Reports', icon: FileText },
        { to: '/images', label: 'X-rays', icon: ImageIcon },
        { to: '/cases', label: 'Cases', icon: BriefcaseMedical },
        { to: '/ai-analysis', label: 'AI Analysis', icon: Bot },
        { to: '/knowledge', label: 'Knowledge', icon: Search },
        { to: '/agent-activity', label: 'Agent Activity', icon: Activity },
        { to: '/settings', label: 'Settings', icon: Settings },
      ]
    : role === 'admin'
      ? [
          { to: '/admin', label: 'Admin dashboard', icon: ShieldCheck },
          { to: '/settings', label: 'Settings', icon: Settings },
        ]
      : [
          { to: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
          { to: '/profile', label: 'My Profile', icon: UserCircle2 },
          { to: '/doctors', label: 'Doctors', icon: Stethoscope },
          { to: '/appointments', label: 'Appointments', icon: CalendarDays },
          { to: '/reports', label: 'Reports', icon: FileText },
          { to: '/images', label: 'X-rays', icon: ImageIcon },
          { to: '/cases', label: 'My Cases', icon: BriefcaseMedical },
          { to: '/ai-analysis', label: 'AI Analysis', icon: Bot },
          { to: '/knowledge', label: 'Knowledge', icon: Search },
          { to: '/settings', label: 'Settings', icon: Settings },
        ];

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand-block">
          <div className="brand-mark"><HeartPulse size={18} /></div>
          <div>
            <strong>MAHIP</strong>
            <small>Clinical intelligence</small>
          </div>
        </div>

        <nav className="nav-list" aria-label="Main navigation">
          {navItems.map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to} className={({ isActive }) => `nav-item ${isActive ? 'active' : ''}`}>
              <Icon size={18} />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>

        <div className="sidebar-footer">
          <div className="user-chip">
            <UserCircle2 size={16} />
            <span>{session.userId || 'Healthcare user'}</span>
          </div>
          <button className="btn btn-ghost btn-block" type="button" onClick={logout}>
            <LogOut size={16} />
            Logout
          </button>
        </div>
      </aside>

      <main className="content-panel">
        <Routes>
          <Route path="/dashboard" element={<RoleDashboardRoute />} />
          <Route path="/profile" element={<ProfilePage />} />
          <Route path="/doctor/apply" element={<DoctorOnlyRoute><DoctorApplicationPage /></DoctorOnlyRoute>} />
          <Route path="/admin" element={<AdminOnlyRoute><AdminPage /></AdminOnlyRoute>} />
          <Route path="/patient/create" element={<PatientOnlyRoute><PatientCreationPage /></PatientOnlyRoute>} />
          <Route path="/patients" element={<DoctorOnlyRoute><PatientsPage /></DoctorOnlyRoute>} />
          <Route path="/patients/:id" element={<DoctorOnlyRoute><PatientDetailPage /></DoctorOnlyRoute>} />
          <Route path="/doctor/patients/new" element={<DoctorOnlyRoute><DoctorWalkInPatientPage /></DoctorOnlyRoute>} />
          <Route path="/doctors" element={<PatientOnlyRoute><DoctorsPage /></PatientOnlyRoute>} />
          <Route path="/appointments" element={<AppointmentsPage />} />
          <Route path="/reports" element={<ReportsPage />} />
          <Route path="/reports/:id" element={<ReportDetailPage />} />
          <Route path="/images" element={<ImagesPage />} />
          <Route path="/images/:id" element={<ImageDetailPage />} />
          <Route path="/cases" element={<CasesPage />} />
          <Route path="/cases/:id" element={<CaseDetailPage />} />
          <Route path="/ai-analysis" element={<AIAnalysisPage />} />
          <Route path="/knowledge" element={<KnowledgePage />} />
          <Route path="/agent-activity" element={<DoctorOnlyRoute><AgentActivityPage /></DoctorOnlyRoute>} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="*" element={<Navigate to="/dashboard" replace />} />
        </Routes>
      </main>
    </div>
  );
}

function DashboardPage() {
  const navigate = useNavigate();
  const { session } = useAuth();
  const { entries } = useEntries();
  const role = normalizeRole(session.role);
  const [doctors, setDoctors] = React.useState([]);
  const [appointments, setAppointments] = React.useState([]);
  const [patient, setPatient] = React.useState(null);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState('');
  const [creatingPatient, setCreatingPatient] = React.useState(false);
  const [createPatientError, setCreatePatientError] = React.useState('');
  const [patientRefresh, setPatientRefresh] = React.useState(0);

  async function handleCreatePatient() {
    setCreatingPatient(true);
    setCreatePatientError('');
    try {
      const created = await createPatient({
        profile_id: session.userId,
        full_name: session.userName || '',
      });
      localStorage.setItem(STORAGE_KEYS.patientId, created.id);
      setPatient(created);
      setPatientRefresh((value) => value + 1);
    } catch (err) {
      setCreatePatientError(err.message || 'Unable to create your patient record. Please try again.');
    } finally {
      setCreatingPatient(false);
    }
  }

  React.useEffect(() => {
    async function loadDashboard() {
      try {
        setLoading(true);
        setError('');
        if (role === 'doctor') {
          const [patientResult, appointmentResult] = await Promise.allSettled([
            listDoctorPatients(),
            getDoctorAppointments(),
          ]);

          if (patientResult.status === 'fulfilled') {
            setDoctors(Array.isArray(patientResult.value) ? patientResult.value : []);
          } else {
            setDoctors([]);
            setError(patientResult.reason?.message || 'Unable to load patients.');
          }

          if (appointmentResult.status === 'fulfilled') {
            setAppointments(
              Array.isArray(appointmentResult.value) ? appointmentResult.value : []
            );
          } else {
            setAppointments([]);
            setError((previous) =>
              [previous, appointmentResult.reason?.message || 'Unable to load appointments.']
                .filter(Boolean)
                .join(' ')
            );
          }

          setPatient(null);
          return;
        }

        const requests = [listDoctors(), getMyPatient()];
        const results = await Promise.allSettled(requests);
        const failures = [];

        if (results[0].status === 'fulfilled') {
          setDoctors(Array.isArray(results[0].value) ? results[0].value : []);
        } else failures.push(results[0].reason?.message || 'Unable to load doctors.');

        if (results[1].status === 'fulfilled') {
          const currentPatient = results[1].value;
          setPatient(currentPatient);
          localStorage.setItem(STORAGE_KEYS.patientId, currentPatient.id);
          try {
            const patientAppointments = await getPatientAppointments(currentPatient.id);
            setAppointments(Array.isArray(patientAppointments) ? patientAppointments : []);
          } catch (appointmentError) {
            failures.push(appointmentError.message || 'Unable to load appointments.');
          }
        } else if (results[1].reason?.message?.includes('Patient record has not been created')) {
          setPatient(null);
          setAppointments([]);
        } else {
          failures.push(results[1].reason?.message || 'Unable to load the patient record.');
          setAppointments([]);
        }

        setError(failures.join(' '));
      } catch (err) {
        setError(err.message || 'Unable to load dashboard data.');
      } finally {
        setLoading(false);
      }
    }

    loadDashboard();
  }, [session.userId, session.role, patientRefresh]);

  if (loading) {
    return <PageLoader title={role === 'doctor' ? 'Doctor Dashboard' : 'Patient Dashboard'} />;
  }

  if (role === 'doctor') {
    const recentCase = (entries.cases || [])[0];
    return (
      <div className="page-content">
        <PageHeader title="Doctor Dashboard" subtitle="Patient context, appointments, reports, imaging, and clinical workflow support." />
        {error && <div className="notice error">{error}</div>}

        <div className="stats-grid">
          <div className="stat-card navy"><span>My Patients</span><strong>{doctors.length || 0}</strong></div>
          <div className="stat-card teal"><span>Appointments</span><strong>{appointments.length || 0}</strong></div>
          <div className="stat-card green"><span>Pending Reviews</span><strong>{recentCase ? '1' : '0'}</strong></div>
          <div className="stat-card navy"><span>Recent Cases</span><strong>{(entries.cases || []).length || 0}</strong></div>
        </div>

        <div className="two-column-grid">
          <section className="panel">
            <div className="panel-head"><h3>Recent Appointments</h3></div>
            {appointments.length ? (
              <div className="list-stack">{appointments.slice(0, 4).map((appointment) => (
                <div className="list-row" key={appointment.id || `${appointment.patient_id}-${appointment.appointment_date}`}>
                  <div>
                    <strong>{appointment.reason || 'Consultation'}</strong>
                    <small>
                      {appointment.patient_name || 'Patient'} ·
                      {' '}{appointment.appointment_date || 'Date unavailable'}
                      {appointment.appointment_time ? ` @ ${appointment.appointment_time}` : ''}
                    </small>
                  </div>
                  <span className="tag">{appointment.status || 'Scheduled'}</span>
                </div>
              ))}</div>
            ) : (
              <EmptyState title="No appointments yet" description="No appointments are currently assigned to you." />
            )}
          </section>

          <section className="panel">
            <div className="panel-head"><h3>Patients Requiring Review</h3></div>
            {doctors.length ? (
              <div className="list-stack">{doctors.slice(0, 4).map((doctor) => (
                <div className="list-row" key={doctor.id || doctor.doctor_id || doctor.profile_id}>
                  <div>
                    <strong>{doctor.full_name || doctor.name || 'Doctor'}</strong>
                    <small>{doctor.specialization || 'Specialization not provided'}</small>
                  </div>
                  <span className="tag">{doctor.is_available === true ? 'Available' : 'Availability not provided'}</span>
                </div>
              ))}</div>
            ) : (
              <EmptyState title="No patients yet" description="Patients associated with your care workflow will appear here." />
            )}
          </section>

          <section className="panel">
            <div className="panel-head"><h3>Recent Reports</h3></div>
            {(entries.reports || []).length ? (
              <div className="list-stack">{(entries.reports || []).slice(0, 3).map((report) => (
                <div className="list-row" key={report.id}><div><strong>{report.file_name || 'Medical report'}</strong><small>{report.analysis_status || 'pending'}</small></div><Link to={`/reports/${report.id}`} className="muted-link">Open</Link></div>
              ))}</div>
            ) : (
              <EmptyState title="No reports yet" description="Recent patient reports will appear here." />
            )}
          </section>

          <section className="panel">
            <div className="panel-head"><h3>Recent X-rays</h3></div>
            {(entries.images || []).length ? (
              <div className="list-stack">{(entries.images || []).slice(0, 3).map((image) => (
                <div className="list-row" key={image.id}><div><strong>{image.file_name || 'Chest X-ray'}</strong><small>{image.analysis_status || 'pending'}</small></div><Link to={`/images/${image.id}`} className="muted-link">Open</Link></div>
              ))}</div>
            ) : (
              <EmptyState title="No X-rays yet" description="Recent imaging studies will appear here." />
            )}
          </section>

          <section className="panel">
            <div className="panel-head"><h3>Recent AI-assisted Cases</h3></div>
            {(entries.cases || []).length ? (
              <div className="list-stack">{(entries.cases || []).slice(0, 3).map((item) => (
                <div className="list-row" key={item.id}><div><strong>{item.status || 'Case'}</strong><small>{item.clinical_summary || 'Summary pending'}</small></div><Link to={`/cases/${item.id}`} className="muted-link">Review</Link></div>
              ))}</div>
            ) : (
              <EmptyState title="No cases requiring review" description="Cases requiring review will appear here." />
            )}
          </section>
        </div>
      </div>
    );
  }

  const stats = [
    { label: 'My Patient Record', value: patient ? 'Available' : 'Not set', tone: 'navy' },
    { label: 'Upcoming Appointments', value: appointments.length, tone: 'teal' },
    { label: 'My Reports', value: (entries.reports || []).length, tone: 'green' },
    { label: 'My X-rays', value: (entries.images || []).length, tone: 'navy' },
  ];

  const recentCase = (entries.cases || [])[0];

  return (
    <div className="page-content">
      <PageHeader title="Patient Dashboard" subtitle="Your health context, appointments, reports, and AI-assisted care workflow." />
      {error && <div className="notice error">{error}</div>}

      <div className="stats-grid">
        {stats.map((stat) => (
          <div className={`stat-card ${stat.tone}`} key={stat.label}>
            <span>{stat.label}</span>
            <strong>{stat.value}</strong>
          </div>
        ))}
      </div>

      <div className="two-column-grid">
        <section className="panel">
          <div className="panel-head"><h3>My Health Snapshot</h3></div>
          {patient ? (
            <div className="detail-list">
              <div><span>Profile ID</span><strong>{patient.profile_id}</strong></div>
              <div><span>Gender</span><strong>{patient.gender || 'Not specified'}</strong></div>
              <div><span>Blood group</span><strong>{patient.blood_group || 'Not specified'}</strong></div>
              <div><span>Medical history</span><strong>{patient.medical_history || 'No history recorded'}</strong></div>
            </div>
          ) : (
            <div className="empty-state">
              <strong>Your patient profile has not been created yet.</strong>
              <p>Create your patient record to connect your healthcare information.</p>
              {createPatientError && <div className="notice error">{createPatientError}</div>}
              <button className="btn btn-primary" type="button" onClick={() => navigate('/patient/create')} disabled={!session.userId}>
                Create Patient Record
              </button>
            </div>
          )}
        </section>

        <section className="panel">
          <div className="panel-head"><h3>Care Team</h3></div>
          {doctors.length ? (
            <div className="list-stack">{doctors.slice(0, 4).map((doctor) => (
              <div className="list-row" key={doctor.id || doctor.doctor_id || doctor.full_name}>
                <div>
                  <strong>{doctor.full_name || doctor.name || 'Doctor'}</strong>
                  <small>{doctor.specialization || 'Specialization not provided'}</small>
                </div>
                <span className="tag">{doctor.is_available === true ? 'Available' : 'Availability not provided'}</span>
              </div>
            ))}</div>
          ) : (
            <EmptyState title="No doctors available" description="Available doctors will appear here once the backend returns records." />
          )}
        </section>

        <section className="panel">
          <div className="panel-head"><h3>My Upcoming Appointments</h3></div>
          {appointments.length ? (
            <div className="list-stack">{appointments.slice(0, 5).map((appointment) => (
              <div className="list-row" key={appointment.id}>
                <div>
                  <strong>{appointment.reason || 'Consultation'}</strong>
                  <small>{appointment.appointment_date} {appointment.appointment_time ? `at ${appointment.appointment_time}` : ''}</small>
                </div>
                <span className="tag">{appointment.status || 'Scheduled'}</span>
              </div>
            ))}</div>
          ) : (
            <EmptyState title="No appointments yet" description="Book an appointment with an available doctor." action={{ label: 'Book Appointment', to: '/appointments' }} />
          )}
        </section>

        <section className="panel">
          <div className="panel-head"><h3>Recent Reports</h3></div>
          {(entries.reports || []).length ? (
            <div className="list-stack">{(entries.reports || []).slice(0, 3).map((report) => (
              <div className="list-row" key={report.id}><div><strong>{report.file_name || 'Medical report'}</strong><small>{report.analysis_status || 'pending'}</small></div><Link to={`/reports/${report.id}`} className="muted-link">Open</Link></div>
            ))}</div>
          ) : (
            <EmptyState title="No reports yet" description="Upload a medical report to begin." />
          )}
        </section>

        <section className="panel">
          <div className="panel-head"><h3>Recent X-Rays</h3></div>
          {(entries.images || []).length ? (
            <div className="list-stack">{(entries.images || []).slice(0, 3).map((image) => (
              <div className="list-row" key={image.id}><div><strong>{image.file_name || 'Chest X-ray'}</strong><small>{image.analysis_status || 'pending'}</small></div><Link to={`/images/${image.id}`} className="muted-link">Open</Link></div>
            ))}</div>
          ) : (
            <EmptyState title="No X-rays yet" description="Upload a chest X-ray for AI-assisted image analysis." />
          )}
        </section>

        <section className="panel">
          <div className="panel-head"><h3>AI-Assisted Case Summary</h3></div>
          {recentCase ? (
            <div className="detail-list">
              <div><span>Status</span><strong>{recentCase.status || 'Active'}</strong></div>
              <div><span>Summary</span><strong>{recentCase.clinical_summary || 'No summary available yet.'}</strong></div>
            </div>
          ) : (
            <EmptyState title="No case summary yet" description="Create or run a case workflow to generate an AI-assisted summary." action={{ label: 'Open Cases', to: '/cases' }} />
          )}
        </section>
      </div>
    </div>
  );
}

function PatientCreationPage() {
  const navigate = useNavigate();
  const { session, setSession } = useAuth();
  const [form, setForm] = React.useState({
    full_name: '',
    date_of_birth: '',
    gender: 'prefer_not_to_say',
    phone_number: '',
    address: '',
    blood_group: '',
    emergency_contact_name: '',
    emergency_contact_phone: '',
    known_allergies: '',
    existing_medical_conditions: '',
    current_medications: '',
    medical_history: '',
  });
  const [submitting, setSubmitting] = React.useState(false);
  const [error, setError] = React.useState('');

  async function handleSubmit(event) {
    event.preventDefault();
    setSubmitting(true);
    setError('');

    try {
      const payload = {
        profile_id: session.userId,
        full_name: form.full_name.trim(),
        date_of_birth: form.date_of_birth || null,
        gender: form.gender || null,
        phone_number: form.phone_number.trim() || null,
        address: form.address.trim() || null,
        blood_group: form.blood_group.trim() || null,
        emergency_contact_name: form.emergency_contact_name.trim() || null,
        emergency_contact_phone: form.emergency_contact_phone.trim() || null,
        known_allergies: form.known_allergies.trim() || null,
        existing_medical_conditions: form.existing_medical_conditions.trim() || null,
        current_medications: form.current_medications.trim() || null,
        medical_history: form.medical_history.trim() || null,
      };

      const created = await createPatient(payload);
      setSession((current) => ({ ...current, patientId: created.id }));
      localStorage.setItem(STORAGE_KEYS.patientId, created.id);
      navigate('/dashboard');
    } catch (err) {
      setError(err.message || 'Unable to create patient profile.');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="page-content">
      <PageHeader title="Create Patient Record" subtitle="Add your essential patient details to connect your care profile." />
      <section className="panel detail-panel">
        <form className="form-stack" onSubmit={handleSubmit}>
          {error && <div className="notice error">{error}</div>}
          <div className="two-column-grid">
            <label>
              <span>Full Name <strong style={{ color: '#b42318' }}>*</strong></span>
              <input type="text" value={form.full_name} onChange={(event) => setForm((current) => ({ ...current, full_name: event.target.value }))} required />
            </label>
            <label>
              <span>Date of Birth <strong style={{ color: '#b42318' }}>*</strong></span>
              <input type="date" value={form.date_of_birth} onChange={(event) => setForm((current) => ({ ...current, date_of_birth: event.target.value }))} required />
            </label>
            <label>
              <span>Gender <strong style={{ color: '#b42318' }}>*</strong></span>
              <select value={form.gender} onChange={(event) => setForm((current) => ({ ...current, gender: event.target.value }))} required>
                <option value="male">Male</option>
                <option value="female">Female</option>
                <option value="other">Other</option>
                <option value="prefer_not_to_say">Prefer not to say</option>
              </select>
            </label>
            <label>
              <span>Phone Number <strong style={{ color: '#b42318' }}>*</strong></span>
              <input type="tel" value={form.phone_number} onChange={(event) => setForm((current) => ({ ...current, phone_number: event.target.value }))} required />
            </label>
            <label style={{ gridColumn: '1 / -1' }}>
              <span>Address <strong style={{ color: '#b42318' }}>*</strong></span>
              <textarea rows="3" value={form.address} onChange={(event) => setForm((current) => ({ ...current, address: event.target.value }))} required />
            </label>
            <label>
              <span>Blood Group</span>
              <input type="text" value={form.blood_group} onChange={(event) => setForm((current) => ({ ...current, blood_group: event.target.value }))} placeholder="A+, O-, etc." />
            </label>
            <label>
              <span>Emergency Contact</span>
              <input type="text" value={form.emergency_contact_name} onChange={(event) => setForm((current) => ({ ...current, emergency_contact_name: event.target.value }))} />
            </label>
            <label>
              <span>Emergency Contact Phone</span>
              <input type="tel" value={form.emergency_contact_phone} onChange={(event) => setForm((current) => ({ ...current, emergency_contact_phone: event.target.value }))} />
            </label>
            <label>
              <span>Known Allergies</span>
              <input type="text" value={form.known_allergies} onChange={(event) => setForm((current) => ({ ...current, known_allergies: event.target.value }))} />
            </label>
            <label>
              <span>Existing Medical Conditions</span>
              <input type="text" value={form.existing_medical_conditions} onChange={(event) => setForm((current) => ({ ...current, existing_medical_conditions: event.target.value }))} />
            </label>
            <label>
              <span>Current Medications</span>
              <input type="text" value={form.current_medications} onChange={(event) => setForm((current) => ({ ...current, current_medications: event.target.value }))} />
            </label>
            <label style={{ gridColumn: '1 / -1' }}>
              <span>Medical History</span>
              <textarea rows="4" value={form.medical_history} onChange={(event) => setForm((current) => ({ ...current, medical_history: event.target.value }))} />
            </label>
          </div>

          <div className="panel-head" style={{ marginBottom: 0, justifyContent: 'flex-end' }}>
            <button type="button" className="btn btn-secondary" onClick={() => navigate('/dashboard')}>Cancel</button>
            <button type="submit" className="btn btn-primary" disabled={submitting}>
              {submitting ? <><LoaderCircle className="spinner" size={16} /> Creating...</> : 'Create Patient Record'}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}

function ProfilePage() {
  const { session } = useAuth();
  const role = normalizeRole(session.role);
  const [patient, setPatient] = React.useState(null);
  const [doctor, setDoctor] = React.useState(null);
  const [loading, setLoading] = React.useState(true);

  React.useEffect(() => {
    async function loadProfile() {
      try {
        setLoading(true);
        if (role === 'doctor') {
          try {
            const currentDoctor = await getMyDoctorProfile();
            setDoctor(currentDoctor || null);
          } catch {
            const doctors = await listDoctors();
            const matchedDoctor = (doctors || []).find((item) => (
              item.profile_id === session.userId ||
              item.id === session.userId ||
              item.user_id === session.userId ||
              item.email === session.userId
            ));
            setDoctor(matchedDoctor || null);
          }
          setPatient(null);
          return;
        }

        const patientRecord = await getMyPatient();
        localStorage.setItem(STORAGE_KEYS.patientId, patientRecord.id);
        setPatient(patientRecord);
      } catch {
        setPatient(null);
        setDoctor(null);
      } finally {
        setLoading(false);
      }
    }

    loadProfile();
  }, [session.userId, session.role]);

  if (loading) return <PageLoader title={role === 'doctor' ? 'Doctor Profile' : 'Profile'} />;

  if (role === 'doctor') {
    if (!doctor) {
      return (
        <div className="page-content">
          <PageHeader title="My Profile" subtitle="Doctor profile and care specialty." />
          <EmptyState title="Doctor profile not available" description="Submit your clinical details to begin the verification process." action={{ label: 'Apply as doctor', to: '/doctor/apply' }} />
        </div>
      );
    }

    return (
      <div className="page-content">
        <PageHeader title="My Profile" subtitle="Doctor profile and clinical availability." />
        <section className="panel detail-panel">
          <div className="detail-list">
            <div><span>Name</span><strong>{doctor.full_name || doctor.name || 'Not provided'}</strong></div>
            <div><span>Specialty</span><strong>{doctor.specialization || doctor.specialty || 'Not provided'}</strong></div>
            <div><span>Verification</span><strong>{doctor.verification_status || 'pending'}</strong></div>
            <div><span>Availability</span><strong>{typeof doctor.is_available === 'boolean' ? (doctor.is_available ? 'Available' : 'Unavailable') : 'Not provided'}</strong></div>
            <div><span>Bio</span><strong>{doctor.bio || 'No biography provided.'}</strong></div>
            {doctor.review_notes ? <div><span>Admin notes</span><strong>{doctor.review_notes}</strong></div> : null}
          </div>
        </section>
      </div>
    );
  }

  if (!patient) {
    return (
      <div className="page-content">
        <PageHeader title="My Profile" subtitle="Personal information and care history." />
        <EmptyState title="Your patient profile has not been created yet." description="Create your patient record to connect your healthcare information." action={{ label: 'Create Patient Record', to: '/patient/create' }} />
      </div>
    );
  }

  return (
    <div className="page-content">
      <PageHeader title="My Profile" subtitle="Clinical profile details." />
      <section className="panel detail-panel">
        <div className="detail-list">
          <div><span>Profile ID</span><strong>{patient.profile_id}</strong></div>
          <div><span>Date of birth</span><strong>{patient.date_of_birth || 'Not specified'}</strong></div>
          <div><span>Gender</span><strong>{patient.gender || 'Not specified'}</strong></div>
          <div><span>Blood group</span><strong>{patient.blood_group || 'Not specified'}</strong></div>
          <div><span>Medical history</span><strong>{patient.medical_history || 'No history recorded'}</strong></div>
          <div><span>Allergies</span><strong>{patient.allergies || 'No allergies recorded'}</strong></div>
          <div><span>Emergency contact</span><strong>{patient.emergency_contact_name || 'Not provided'}</strong></div>
          <div><span>Contact phone</span><strong>{patient.emergency_contact_phone || 'Not provided'}</strong></div>
        </div>
      </section>
    </div>
  );
}

function DoctorApplicationPage() {
  const navigate = useNavigate();
  const [form, setForm] = React.useState({
    specialization: '',
    qualification: '',
    experience_years: '',
    license_number: '',
    consultation_fee: '',
    bio: '',
  });
  const [submitting, setSubmitting] = React.useState(false);
  const [error, setError] = React.useState('');

  async function handleSubmit(event) {
    event.preventDefault();
    setSubmitting(true);
    setError('');

    try {
      await createDoctorApplication({
        specialization: form.specialization.trim(),
        qualification: form.qualification.trim() || null,
        experience_years: form.experience_years === '' ? null : Number(form.experience_years),
        license_number: form.license_number.trim() || null,
        consultation_fee: form.consultation_fee === '' ? null : Number(form.consultation_fee),
        bio: form.bio.trim() || null,
      });
      navigate('/profile');
    } catch (err) {
      setError(err.message || 'Unable to submit your doctor profile.');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="page-content">
      <PageHeader title="Doctor verification" subtitle="Submit your professional information for MAHIP review." />
      <section className="panel detail-panel">
        <form className="form-stack" onSubmit={handleSubmit}>
          {error && <div className="notice error">{error}</div>}
          <div className="two-column-grid">
            <label>
              <span>Specialization <strong style={{ color: '#b42318' }}>*</strong></span>
              <input type="text" value={form.specialization} onChange={(event) => setForm((current) => ({ ...current, specialization: event.target.value }))} required />
            </label>
            <label>
              <span>Qualification</span>
              <input type="text" value={form.qualification} onChange={(event) => setForm((current) => ({ ...current, qualification: event.target.value }))} />
            </label>
            <label>
              <span>Experience (years)</span>
              <input type="number" min="0" value={form.experience_years} onChange={(event) => setForm((current) => ({ ...current, experience_years: event.target.value }))} />
            </label>
            <label>
              <span>License Number</span>
              <input type="text" value={form.license_number} onChange={(event) => setForm((current) => ({ ...current, license_number: event.target.value }))} />
            </label>
            <label>
              <span>Consultation Fee</span>
              <input type="number" min="0" step="0.01" value={form.consultation_fee} onChange={(event) => setForm((current) => ({ ...current, consultation_fee: event.target.value }))} />
            </label>
            <label style={{ gridColumn: '1 / -1' }}>
              <span>Professional Bio</span>
              <textarea rows="5" value={form.bio} onChange={(event) => setForm((current) => ({ ...current, bio: event.target.value }))} />
            </label>
          </div>

          <div className="panel-head" style={{ marginBottom: 0, justifyContent: 'flex-end' }}>
            <button type="button" className="btn btn-secondary" onClick={() => navigate('/profile')}>Cancel</button>
            <button type="submit" className="btn btn-primary" disabled={submitting}>
              {submitting ? <><LoaderCircle className="spinner" size={16} /> Submitting...</> : 'Submit for Review'}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}

function PatientsPage() {
  const { session } = useAuth();
  const [patients, setPatients] = React.useState([]);
  const [search, setSearch] = React.useState('');
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState('');

  async function loadPatients(value = search) {
    try {
      setLoading(true);
      setError('');
      setPatients(await listDoctorPatients(value));
    } catch (err) {
      setError(err.message || 'Unable to load assigned patients.');
    } finally {
      setLoading(false);
    }
  }

  React.useEffect(() => { loadPatients(''); }, []);

  if (normalizeRole(session.role) !== 'doctor') {
    return <Navigate to="/dashboard" replace />;
  }

  return (
    <div className="page-content">
      <PageHeader title="Patients" subtitle="Authorized patient records and care workflow visibility." />
      <div className="panel-head">
        <input aria-label="Search patients" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search name, record ID or phone" />
        <div className="inline-actions">
          <button type="button" className="btn btn-secondary" onClick={() => loadPatients()}>Search</button>
          <Link to="/doctor/patients/new" className="btn btn-primary">Add walk-in patient</Link>
        </div>
      </div>
      {error && <div className="notice error">{error}</div>}
      <section className="panel">
        <div className="panel-head"><h3>Assigned patients</h3></div>
        {loading ? <PageLoader title="Loading patients" /> : patients.length ? (
          <div className="list-stack">
            {patients.map((patient) => (
              <div className="list-row" key={patient.id}>
                <div><strong>{patient.full_name || 'Registered patient'}</strong><small>{patient.record_number || patient.id} · {patient.patient_type || 'registered'} · {patient.consultations_count || 0} consultation(s) · {patient.reports_count || 0} report(s) · {patient.images_count || 0} image(s)</small></div>
                <Link to={`/patients/${patient.id}`} className="muted-link">Open history</Link>
              </div>
            ))}
          </div>
        ) : <EmptyState title="No patients yet" description="Add a walk-in patient or establish an authorized care relationship." />}
      </section>
    </div>
  );
}

function DoctorWalkInPatientPage() {
  const navigate = useNavigate();
  const [form, setForm] = React.useState({ full_name: '', date_of_birth: '', gender: '', contact_phone: '', medical_history: '', allergies: '', existing_conditions: '', current_medications: '', initial_observations: '' });
  const [error, setError] = React.useState('');
  const [saving, setSaving] = React.useState(false);

  async function submit(event) {
    event.preventDefault();
    setSaving(true); setError('');
    try {
      const patient = await createWalkInPatient(form);
      navigate(`/patients/${patient.id}`);
    } catch (err) {
      setError(err.message || 'Unable to create walk-in patient.');
    } finally { setSaving(false); }
  }

  return <div className="page-content">
    <PageHeader title="Add walk-in patient" subtitle="Create a secure doctor-managed record without requiring a MAHIP account." />
    <form className="panel form-stack" onSubmit={submit}>
      {error && <div className="notice error">{error}</div>}
      <label><span>Full name</span><input required value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} /></label>
      <div className="form-grid">
        <label><span>Date of birth</span><input type="date" value={form.date_of_birth} onChange={(e) => setForm({ ...form, date_of_birth: e.target.value })} /></label>
        <label><span>Sex</span><select value={form.gender} onChange={(e) => setForm({ ...form, gender: e.target.value })}><option value="">Not specified</option><option value="male">Male</option><option value="female">Female</option><option value="other">Other</option></select></label>
        <label><span>Contact phone</span><input value={form.contact_phone} onChange={(e) => setForm({ ...form, contact_phone: e.target.value })} /></label>
      </div>
      <label><span>Medical history</span><textarea rows={3} value={form.medical_history} onChange={(e) => setForm({ ...form, medical_history: e.target.value })} /></label>
      <label><span>Allergies</span><textarea rows={2} value={form.allergies} onChange={(e) => setForm({ ...form, allergies: e.target.value })} /></label>
      <label><span>Existing conditions</span><textarea rows={2} value={form.existing_conditions} onChange={(e) => setForm({ ...form, existing_conditions: e.target.value })} /></label>
      <label><span>Current medications</span><textarea rows={2} value={form.current_medications} onChange={(e) => setForm({ ...form, current_medications: e.target.value })} /></label>
      <label><span>Initial observations</span><textarea rows={3} value={form.initial_observations} onChange={(e) => setForm({ ...form, initial_observations: e.target.value })} /></label>
      <button className="btn btn-primary" type="submit" disabled={saving}>{saving ? 'Creating record...' : 'Create patient record'}</button>
    </form>
  </div>;
}

function PatientDetailPage() {
  const { id } = useParams();
  const [patient, setPatient] = React.useState(null);
  const [history, setHistory] = React.useState([]);
  const [reports, setReports] = React.useState([]);
  const [images, setImages] = React.useState([]);
  const [cases, setCases] = React.useState([]);
  const [consultation, setConsultation] = React.useState({ symptoms: '', clinical_notes: '', recommendations: '', follow_up_date: '' });
  const [savingConsultation, setSavingConsultation] = React.useState(false);
  const [consultationError, setConsultationError] = React.useState('');
  const [loading, setLoading] = React.useState(true);

  React.useEffect(() => {
    Promise.all([getPatient(id), getPatientHistory(id).catch(() => ({ consultations: [] }))])
      .then(([record, timeline]) => { setPatient(record); setHistory(timeline.consultations || []); setReports(timeline.reports || []); setImages(timeline.images || []); setCases(timeline.cases || []); })
      .catch(() => setPatient(null))
      .finally(() => setLoading(false));
  }, [id]);

  if (loading) return <PageLoader title="Patient details" />;
  if (!patient) return <EmptyState title="Patient not found." description="The requested patient record was not returned by the backend." />;

  async function saveConsultation(event) {
    event.preventDefault();
    setSavingConsultation(true); setConsultationError('');
    try {
      const saved = await createConsultation(id, consultation);
      setHistory((items) => [saved, ...items]);
      setConsultation({ symptoms: '', clinical_notes: '', recommendations: '', follow_up_date: '' });
    } catch (err) {
      setConsultationError(err.message || 'Unable to save consultation.');
    } finally { setSavingConsultation(false); }
  }

  return (
    <div className="page-content">
      <PageHeader title="Patient record" subtitle={`Showing history for ${patient.full_name || patient.record_number || patient.id}`} />
      <section className="panel detail-panel">
        <div className="detail-list">
          <div><span>Patient ID</span><strong>{patient.id}</strong></div>
          <div><span>Record number</span><strong>{patient.record_number || 'Registered account'}</strong></div>
          <div><span>Patient type</span><strong>{patient.patient_type || 'registered'}</strong></div>
          <div><span>Profile ID</span><strong>{patient.profile_id}</strong></div>
          <div><span>Date of birth</span><strong>{patient.date_of_birth || 'Not specified'}</strong></div>
          <div><span>Gender</span><strong>{patient.gender || 'Not specified'}</strong></div>
          <div><span>Blood group</span><strong>{patient.blood_group || 'Not specified'}</strong></div>
          <div><span>Medical history</span><strong>{patient.medical_history || 'No history recorded'}</strong></div>
        </div>
      </section>
      <section className="panel">
        <div className="panel-head"><h3>Consultation history</h3><span className="muted-text">{history.length} consultation(s)</span></div>
        {history.length ? <div className="list-stack">{history.map((item) => <div className="list-row" key={item.id}><div><strong>{new Date(item.created_at).toLocaleString()}</strong><small>{item.symptoms || 'No symptoms recorded'}</small><small>{item.clinical_notes || 'No clinical notes recorded'}</small></div></div>)}</div> : <EmptyState title="No consultations yet" description="This patient’s saved consultations will appear here." />}
      </section>
      <div className="two-column-grid">
        <section className="panel"><div className="panel-head"><h3>Medical reports</h3></div>{reports.length ? <div className="list-stack">{reports.map((report) => <div className="list-row report-list-item" key={report.id}><div><strong>{report.file_name}</strong><small>{humanAnalysisStatus(report.analysis_result, report.analysis_status)} · {report.uploaded_at ? new Date(report.uploaded_at).toLocaleDateString() : ''}</small><ReportAnalysisView report={report} /></div></div>)}</div> : <EmptyState title="No reports" description="Uploaded reports will remain attached to this patient." />}</section>
        <section className="panel"><div className="panel-head"><h3>Chest X-rays</h3></div>{images.length ? <div className="list-stack">{images.map((image) => <div className="list-row" key={image.id}><div><strong>{image.file_name}</strong><small>{image.analysis_status} · {image.analysis_result?.model_architecture || image.model_name || 'Model pending'}</small>{image.analysis_result?.prediction && <p>Research classifier output: {image.analysis_result.prediction} · score {image.analysis_result.confidence} (not clinically calibrated)</p>}<small>{image.analysis_result?.clinical_note || ''}</small></div></div>)}</div> : <EmptyState title="No X-rays" description="Uploaded images will remain attached to this patient." />}</section>
      </div>
      <section className="panel"><div className="panel-head"><h3>AI analysis history</h3></div>{cases.length ? <div className="list-stack">{cases.map((item) => <div className="list-row" key={item.id}><div><strong>{item.status || 'Case'}</strong><small>{item.clinical_summary || 'Clinical summary pending'}</small></div><Link to={`/cases/${item.id}`} className="muted-link">Review</Link></div>)}</div> : <EmptyState title="No saved AI analyses" description="Completed analyses linked to consultations will appear here." />}</section>
      <section className="panel">
        <div className="panel-head"><h3>Save consultation</h3><span className="muted-text">Each consultation is retained separately.</span></div>
        <form className="form-stack" onSubmit={saveConsultation}>
          {consultationError && <div className="notice error">{consultationError}</div>}
          <label><span>Current symptoms</span><textarea rows={3} value={consultation.symptoms} onChange={(e) => setConsultation({ ...consultation, symptoms: e.target.value })} /></label>
          <label><span>Clinical notes</span><textarea rows={3} value={consultation.clinical_notes} onChange={(e) => setConsultation({ ...consultation, clinical_notes: e.target.value })} required /></label>
          <label><span>Recommendations</span><textarea rows={3} value={consultation.recommendations} onChange={(e) => setConsultation({ ...consultation, recommendations: e.target.value })} /></label>
          <label><span>Follow-up date</span><input type="date" value={consultation.follow_up_date} onChange={(e) => setConsultation({ ...consultation, follow_up_date: e.target.value })} /></label>
          <button className="btn btn-primary" type="submit" disabled={savingConsultation}>{savingConsultation ? 'Saving...' : 'Save consultation'}</button>
        </form>
      </section>
    </div>
  );
}

function DoctorsPage() {
  const [searchParams] = useSearchParams();
  const [doctors, setDoctors] = React.useState([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState('');

  React.useEffect(() => {
    listDoctors()
      .then((data) => setDoctors(data || []))
      .catch((err) => setError(err.message || 'Unable to load doctors.'))
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <PageLoader title="Doctors" />;

  return (
    <div className="page-content">
      <PageHeader title="Doctors" subtitle="Medical specialist records returned by the backend." />
      {error ? <div className="notice error">Unable to load doctors. Please try again. {error}</div> : doctors.length ? (
        <div className="card-grid">
          {doctors.map((doctor) => (
            <div className="panel card-tile" key={doctor.id}>
              <div className="card-headline">
                <div className="icon-pill"><Stethoscope size={16} /></div>
                <div>
                  <strong>{doctor.name || `Doctor ${doctor.id}`}</strong>
                  <small>{doctor.specialization || 'Specialization not provided'}</small>
                </div>
              </div>
              {doctor.bio && <p>{doctor.bio}</p>}
              <div className="detail-list">
                <div><span>Qualification</span><strong>{doctor.qualification || 'Not provided'}</strong></div>
                <div><span>Experience</span><strong>{doctor.experience_years ?? 'Not provided'}{doctor.experience_years == null ? '' : ' years'}</strong></div>
                <div><span>Consultation fee</span><strong>{doctor.consultation_fee == null ? 'Not provided' : doctor.consultation_fee}</strong></div>
              </div>
              <span className="tag">{doctor.is_available ? 'Available' : 'Unavailable'}</span>
              <Link
                className="btn btn-primary"
                to={`/appointments?doctor_id=${encodeURIComponent(doctor.id)}`}
                aria-disabled={!doctor.is_available}
                onClick={(event) => { if (!doctor.is_available) event.preventDefault(); }}
              >
                Book Appointment
              </Link>
            </div>
          ))}
        </div>
      ) : (
        <EmptyState title="No doctors are currently available." description="There are no doctor records configured in the backend yet." />
      )}
    </div>
  );
}

function AppointmentsPage() {
  const { session } = useAuth();
  const [searchParams] = useSearchParams();
  const role = normalizeRole(session.role);
  const [doctors, setDoctors] = React.useState([]);
  const [appointments, setAppointments] = React.useState([]);
  const [appointmentsLoading, setAppointmentsLoading] = React.useState(true);
  const [appointmentsError, setAppointmentsError] = React.useState('');
  const [doctorsLoading, setDoctorsLoading] = React.useState(true);
  const [doctorsError, setDoctorsError] = React.useState('');
  const [form, setForm] = React.useState({
    patient_id: '',
    doctor_id: searchParams.get('doctor_id') || '',
    appointment_date: '',
    appointment_time: '09:00',
    reason: '',
  });
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState('');
  const [updatingAppointmentId, setUpdatingAppointmentId] = React.useState('');

  React.useEffect(() => {
    let active = true;
    if (role === 'doctor') {
      async function loadDoctorAppointments() {
        setAppointmentsLoading(true);
        setAppointmentsError('');

        try {
          const result = await getDoctorAppointments();

          if (active) {
            setAppointments(Array.isArray(result) ? result : []);
          }
        } catch (err) {
          if (active) {
            setAppointments([]);
            setAppointmentsError(err.message || 'Unable to load appointments.');
          }
        } finally {
          if (active) setAppointmentsLoading(false);
        }
      }

      loadDoctorAppointments();

      return () => {
        active = false;
      };
    }

    if (role !== 'patient') {
      setAppointmentsLoading(false);
      setDoctorsLoading(false);
      return () => {
        active = false;
      };
    }

    async function loadAppointmentData() {
      setAppointmentsLoading(true);
      setDoctorsLoading(true);
      setAppointmentsError('');
      setDoctorsError('');
      const [doctorResult, patientResult] = await Promise.allSettled([listDoctors(), getMyPatient()]);

      if (!active) return;
      if (doctorResult.status === 'fulfilled') {
        setDoctors(Array.isArray(doctorResult.value) ? doctorResult.value : []);
      } else {
        setDoctors([]);
        setDoctorsError('Unable to load doctors. Please try again.');
      }
      setDoctorsLoading(false);

      if (patientResult.status === 'fulfilled') {
        const patientId = patientResult.value.id;
        localStorage.setItem(STORAGE_KEYS.patientId, patientId);
        setForm((prev) => ({ ...prev, patient_id: patientId }));
        try {
          const patientAppointments = await getPatientAppointments(patientId);
          if (active) setAppointments(Array.isArray(patientAppointments) ? patientAppointments : []);
        } catch (err) {
          if (active) setAppointmentsError(err.message || 'Unable to load appointments.');
        }
      } else {
        setAppointments([]);
        setForm((prev) => ({ ...prev, patient_id: '' }));
        if (active) setAppointmentsError('Create your patient record before booking an appointment.');
      }
      if (active) setAppointmentsLoading(false);
    }

    loadAppointmentData().catch((err) => {
      if (active) {
        setAppointmentsError(err.message || 'Unable to load appointment data.');
        setAppointmentsLoading(false);
        setDoctorsLoading(false);
      }
    });

    return () => { active = false; };
  }, [session.userId, role]);

  async function handleDoctorStatusUpdate(appointmentId, status) {
    if (role !== 'doctor' || updatingAppointmentId) return;

    const appointment = appointments.find((item) => item.id === appointmentId);
    if (!appointment || !['scheduled', 'confirmed'].includes(appointment.status)) return;

    const action = status === 'confirmed' ? 'accept' : 'cancel';

    if (!window.confirm(`Are you sure you want to ${action} this appointment?`)) {
      return;
    }
    setAppointmentsError('');
    setUpdatingAppointmentId(appointmentId);

    try {
      const updated = await updateAppointmentStatus(appointmentId, status);

      setAppointments((current) =>
        current.map((appointment) =>
          appointment.id === appointmentId
            ? { ...appointment, ...updated }
            : appointment
        )
      );
    } catch (err) {
      setAppointmentsError(
        err.message || `Unable to ${action} appointment.`
      );
    } finally {
      setUpdatingAppointmentId('');
    }
  }
  async function handleSubmit(e) {
    e.preventDefault();
    if (role !== 'patient') return;
    setLoading(true);
    setError('');

    try {
      const appointment = await createAppointment(form);
      setAppointments((current) => [appointment, ...current.filter((item) => item.id !== appointment.id)]);
      setForm({ ...form, doctor_id: '', appointment_date: '', appointment_time: '09:00', reason: '' });
      const patientId = localStorage.getItem(STORAGE_KEYS.patientId);
      if (patientId) {
        try {
          const currentAppointments = await getPatientAppointments(patientId);
          setAppointments(Array.isArray(currentAppointments) ? currentAppointments : []);
          setAppointmentsError('');
        } catch (err) {
          setAppointmentsError(err.message || 'Appointment was created, but the list could not be refreshed.');
        }
      }
    } catch (err) {
      setError(err.message || 'Unable to create appointment.');
    } finally {
      setLoading(false);
    }
  }

  if (role === 'doctor') {
    return (
      <div className="page-content">
        <PageHeader
          title="Appointments"
          subtitle="Review incoming and scheduled patient visits."
        />

        {appointmentsError && (
          <div className="notice error">{appointmentsError}</div>
        )}

        <section className="panel">
          <div className="panel-head">
            <h3>All Patient Appointments</h3>
            <span className="tag">{appointments.length} appointments</span>
          </div>

          {appointmentsLoading ? (
            <p className="muted-text">Loading appointments...</p>
          ) : appointments.length ? (
            <div className="list-stack">
              {appointments.map((appointment) => (
                <div className="list-row" key={appointment.id || `${appointment.patient_id}-${appointment.appointment_date}-${appointment.appointment_time}`}>
                  <div>
                    <strong>{appointment.patient_name || 'Patient'}</strong>
                    <small>
                      {appointment.reason || 'Consultation'}
                      {' · '}
                      {appointment.appointment_date}
                      {' @ '}
                      {appointment.appointment_time}
                    </small>
                    <small>
                      Status: {appointment.status}
                    </small>
                  </div>

                  <div className="appointment-actions">
                    {appointment.status === 'scheduled' && (
                      <>
                      <button
                        type="button"
                        className="btn btn-accept"
                        onClick={() => handleDoctorStatusUpdate(appointment.id, 'confirmed')}
                        disabled={updatingAppointmentId === appointment.id}
                      >
                        {updatingAppointmentId === appointment.id ? 'Updating...' : 'Accept'}
                      </button>
                      <button
                        type="button"
                        className="btn btn-danger"
                        onClick={() => handleDoctorStatusUpdate(appointment.id, 'cancelled')}
                        disabled={updatingAppointmentId === appointment.id}
                      >
                        Cancel
                      </button>
                      </>
                    )}

                    {appointment.status === 'confirmed' && (
                      <button
                        type="button"
                        className="btn btn-danger"
                        onClick={() => handleDoctorStatusUpdate(appointment.id, 'cancelled')}
                        disabled={updatingAppointmentId === appointment.id}
                      >
                        {updatingAppointmentId === appointment.id ? 'Updating...' : 'Cancel'}
                      </button>
                    )}

                    {['cancelled', 'completed', 'no_show'].includes(appointment.status) && (
                      <span className="tag">{appointment.status}</span>
                    )}

                    {!['scheduled', 'confirmed', 'cancelled', 'completed', 'no_show'].includes(appointment.status) && (
                      <span className="tag">{appointment.status || 'unknown'}</span>
                    )}
                </div>
              </div>
              ))}
            </div>
          ) : (
            <EmptyState
              title="No appointments yet"
              description="Appointments booked by your patients will appear here."
            />
          )}
        </section>
      </div>
    );
  }

  if (role !== 'patient') {
    return (
      <div className="page-content">
        <PageHeader title="Appointments" subtitle="Appointment access is limited to patients and doctors." />
        <div className="notice info">This account does not have appointment management access.</div>
      </div>
    );
  }

  return (
    <div className="page-content">
      <PageHeader title="Appointments" subtitle="Schedule and review patient appointments." />
      <div className="two-column-grid">
        <section className="panel">
          <div className="panel-head"><h3>Book an appointment</h3></div>
          <form onSubmit={handleSubmit} className="form-stack">
            <label>
              <span>Patient ID</span>
              <input type="text" value={form.patient_id || ''} readOnly required />
            </label>
            <label>
              <span>Doctor</span>
              <select value={form.doctor_id} onChange={(e) => setForm({ ...form, doctor_id: e.target.value })} required disabled={doctorsLoading || Boolean(doctorsError)}>
                <option value="">{doctorsLoading ? 'Loading doctors...' : doctorsError ? 'Doctors unavailable' : 'Select a doctor'}</option>
                {doctors.map((doctor) => (
                  <option key={doctor.id} value={doctor.id} disabled={doctor.is_available === false}>
                    {doctor.name || `Doctor ${doctor.id}`} {doctor.is_available === false ? '(Unavailable)' : ''}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span>Date</span>
              <input type="date" value={form.appointment_date} onChange={(e) => setForm({ ...form, appointment_date: e.target.value })} required />
            </label>
            <label>
              <span>Time</span>
              <input type="time" value={form.appointment_time} onChange={(e) => setForm({ ...form, appointment_time: e.target.value })} required />
            </label>
            <label>
              <span>Reason</span>
              <textarea rows={3} value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} placeholder="Reason for consultation" />
            </label>
            {doctorsError && <div className="notice error">{doctorsError}</div>}
            {error && <div className="notice error">{error}</div>}
            <button className="btn btn-primary" type="submit" disabled={loading || !form.patient_id || !doctors.length || Boolean(doctorsError)}>
              {loading ? <><LoaderCircle className="spinner" size={16} /> Saving...</> : 'Create appointment'}
            </button>
          </form>
        </section>

        <section className="panel">
          <div className="panel-head"><h3>My upcoming appointments</h3></div>
          {appointmentsError && <div className="notice error">{appointmentsError}</div>}
          {appointmentsLoading ? <p className="muted-text">Loading appointments...</p> : appointments.length ? (
            <div className="list-stack">
              {appointments.map((appointment) => (
                <div className="list-row" key={appointment.id || `${appointment.doctor_id}-${appointment.appointment_date}-${appointment.appointment_time}`}>
                  <div>
                    <strong>{appointment.reason || 'No reason provided'}</strong>
                    <small>{appointment.appointment_date} @ {appointment.appointment_time}</small>
                  </div>
                  <span className="tag">{appointment.status || 'Scheduled'}</span>
                </div>
              ))}
            </div>
          ) : (
            <EmptyState title="No appointments yet" description="Book an appointment with an available doctor." />
          )}
        </section>
      </div>
    </div>
  );
}

function ReportsPage() {
  const { session } = useAuth();
  const { entries, addEntry, updateEntries } = useEntries();
  const [patients, setPatients] = React.useState([]);
  const [selectedPatientId, setSelectedPatientId] = React.useState(localStorage.getItem(STORAGE_KEYS.patientId) || session.patientId || '');
  const [file, setFile] = React.useState(null);
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState('');
  const [status, setStatus] = React.useState('');

  React.useEffect(() => {
    if (normalizeRole(session.role) !== 'doctor') return;
    listDoctorPatients().then((items) => {
      setPatients(items || []);
      if (!selectedPatientId && items?.[0]?.id) setSelectedPatientId(items[0].id);
    }).catch((err) => setError(err.message || 'Unable to load assigned patients.'));
  }, [session.role]);

  async function handleUpload(e) {
    e.preventDefault();
    const patientId = normalizeRole(session.role) === 'doctor' ? selectedPatientId : localStorage.getItem(STORAGE_KEYS.patientId) || session.patientId || '';
    if (!patientId || !file) {
      setError('Create a patient profile and choose a PDF, TXT, PNG, or JPEG report file.');
      return;
    }

    let uploadedRecord = null;
    try {
      setLoading(true);
      setError('');
      setStatus('Uploading');
      const uploaded = await uploadReport({ patientId, file });
      uploadedRecord = uploaded;
      addEntry('reports', uploaded);
      setStatus('Processing');
      const analysisJob = await analyzeReport(uploaded.id);
      const analyzedRecord = await waitForAnalysis(getReport, uploaded.id, 'Report', analysisJob.job_id);
      updateEntries('reports', (current) => [analyzedRecord, ...current.filter((item) => item.id !== uploaded.id)]);
      setStatus('Completed');
      setFile(null);
      e.target.reset();
    } catch (err) {
      setStatus(err.analysisRecord?.analysis_status || (uploadedRecord ? 'Check status' : 'Failed'));
      if (err.analysisRecord) {
        updateEntries('reports', (current) => [err.analysisRecord, ...current.filter((item) => item.id !== err.analysisRecord.id)]);
      } else if (uploadedRecord) {
        updateEntries('reports', (current) => [uploadedRecord, ...current.filter((item) => item.id !== uploadedRecord.id)]);
      }
      setError(err.message || 'Unable to process this report. Please try again.');
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="page-content">
      <PageHeader title="Medical reports" subtitle="Upload digital or scanned PDF, TXT, PNG, or JPEG reports for evidence extraction and analysis." />
      <div className="two-column-grid">
        <section className="panel">
          <div className="panel-head"><h3>Upload report</h3></div>
          <form onSubmit={handleUpload} className="form-stack">
            <label>
              <span>Patient ID</span>
              {normalizeRole(session.role) === 'doctor' ? <select value={selectedPatientId} onChange={(e) => setSelectedPatientId(e.target.value)} required><option value="">Select an assigned patient</option>{patients.map((patient) => <option key={patient.id} value={patient.id}>{patient.full_name || patient.record_number || patient.id}</option>)}</select> : <input type="text" value={localStorage.getItem(STORAGE_KEYS.patientId) || session.patientId || ''} readOnly />}
            </label>
            <label>
              <span>Report file</span>
              <input type="file" accept="application/pdf,text/plain,image/png,image/jpeg,.pdf,.txt,.png,.jpg,.jpeg" onChange={(e) => setFile(e.target.files?.[0] || null)} required />
            </label>
            {error && <div className="notice error">{error}</div>}
            {status && <div className="notice info">Status: {status}</div>}
            <button className="btn btn-primary" type="submit" disabled={loading}>
              {loading ? <><LoaderCircle className="spinner" size={16} /> Uploading...</> : 'Upload and analyze'}
            </button>
          </form>
        </section>

        <section className="panel">
          <div className="panel-head"><h3>Recent reports</h3></div>
          {(entries.reports || []).length ? (
            <div className="list-stack">
              {(entries.reports || []).map((report) => (
                <div className="list-row" key={report.id}>
                  <div>
                    <strong>{report.file_name || 'Medical report'}</strong>
                    <small>{report.analysis_status || 'pending'}</small>
                  </div>
                  <Link to={`/reports/${report.id}`} className="muted-link">Open</Link>
                </div>
              ))}
            </div>
          ) : (
            <EmptyState title="No medical reports yet." description="Upload your first report to begin." action={{ label: 'Upload report', to: '/reports' }} />
          )}
        </section>
      </div>
    </div>
  );
}

function humanAnalysisStatus(analysis, recordStatus) {
  const status = analysis?.status || recordStatus || 'pending';
  if (status === 'completed' && analysis?.analysis_mode === 'gemini_assisted') return 'Gemini-assisted · completed';
  if (status === 'partial_analysis') return 'Partial analysis · source evidence available';
  if (status === 'analysis_unavailable') return 'Evidence extracted · AI summary unavailable';
  if (status === 'failed') return 'Analysis failed';
  if (status === 'processing') return 'Analysis in progress';
  return 'Pending analysis';
}

function interpretationLabel(value) {
  return ({
    high: 'High',
    low: 'Low',
    within_reported_range: 'Within reported range',
    unknown: 'Not determined',
  })[value] || 'Not determined';
}

function LaboratoryResultsTable({ values = [], patientView = false }) {
  if (!values.length) return <EmptyState title="No laboratory values extracted" description="The report did not contain a complete, unambiguous laboratory row." />;
  return (
    <div className="table-scroll">
      <table className="data-table laboratory-table">
        <thead><tr><th>Test</th><th>Result</th><th>Unit</th><th>Reported interval</th><th>Comparison</th>{!patientView && <th>Source page</th>}</tr></thead>
        <tbody>{values.map((item, index) => (
          <tr key={`${item.test_name || 'test'}-${item.value || 'value'}-${index}`}>
            <td><strong>{item.test_name || 'Unnamed test'}</strong></td>
            <td>{item.value || 'Not provided'}</td>
            <td>{item.unit || 'Not provided'}</td>
            <td>{item.reference_range || 'Not provided'}</td>
            <td><span className={`result-tag result-${item.interpretation || 'unknown'}`}>{interpretationLabel(item.interpretation)}</span></td>
            {!patientView && <td>{item.page || 'Not recorded'}</td>}
          </tr>
        ))}</tbody>
      </table>
    </div>
  );
}

function EvidenceList({ title, items = [], emptyText, patientView = false }) {
  if (!items.length) return null;
  const list = <ul className="evidence-list">{items.map((item, index) => {
        const text = typeof item === 'string' ? item : item?.finding || item?.evidence?.join(' ') || '';
        const provenance = typeof item === 'object' && item?.provenance ? item.provenance.replaceAll('_', ' ') : null;
        return <li key={`${title}-${index}`}><span>{text}</span>{!patientView && provenance && <small>Source: {provenance}</small>}</li>;
      })}</ul>;
  return title ? <details className="evidence-details"><summary>{title} <span className="muted-text">({items.length})</span></summary>{list}</details> : list;
}

function PatientFriendlyExplanation({ analysis }) {
  const values = analysis?.laboratory_values || [];
  const abnormal = values.filter((item) => ['high', 'low'].includes(item.interpretation));
  const normal = values.filter((item) => item.interpretation === 'within_reported_range');
  const abnormalText = abnormal.length
    ? `Your report shows ${abnormal.map((item) => `${item.test_name} is ${item.interpretation} compared with the range printed by the laboratory`).join('; ')}.`
    : 'No high or low results were identified from the values that could be compared with the printed laboratory ranges.';
  const normalText = normal.length
    ? ` ${normal.map((item) => item.test_name).join(', ')} ${normal.length === 1 ? 'is' : 'are'} within the reported range${normal.length === 1 ? '' : 's'}.`
    : '';
  return <p className="patient-explanation">{abnormalText}{normalText} These results alone do not confirm a medical condition. Your doctor can explain them together with your symptoms, medical history, examination, and any repeat testing.</p>;
}

function AnalysisStatus({ analysis, recordStatus }) {
  const status = analysis?.status || recordStatus || 'pending';
  const tone = ['failed'].includes(status) ? 'error' : ['analysis_unavailable', 'partial_analysis'].includes(status) ? 'info' : 'success';
  return <div className={`notice ${tone}`}><strong>{humanAnalysisStatus(analysis, recordStatus)}</strong>{analysis?.llm_status && <span> · {analysis.llm_status.replaceAll('_', ' ')}</span>}</div>;
}

function ReportAnalysisView({ report, patientView = false }) {
  const analysis = report?.analysis_result;
  if (!analysis) return <div className="notice info">No analysis has been returned yet. The report may still be processing.</div>;
  const knowledgeSources = analysis.relevant_knowledge?.sources || [];
  return (
    <div className={`report-analysis ${patientView ? 'patient-report-analysis' : 'doctor-report-analysis'}`}>
      <AnalysisStatus analysis={analysis} recordStatus={report.analysis_status} />
      {patientView ? <PatientFriendlyExplanation analysis={analysis} /> : <p className="clinical-summary">{analysis.summary || 'No clinical summary was returned.'}</p>}
      <section className="analysis-section"><h4>Laboratory findings</h4><LaboratoryResultsTable values={analysis.laboratory_values || []} patientView={patientView} /></section>
      <section className="analysis-section"><h4>{patientView ? 'What the report shows' : 'Important findings'}</h4><EvidenceList items={analysis.important_findings || []} patientView={patientView} /></section>
      {!patientView && <>
        <section className="analysis-section"><h4>Supporting evidence</h4><EvidenceList title="Show source evidence" items={analysis.supporting_evidence || []} /></section>
        <section className="analysis-section"><h4>Conflicting evidence</h4><EvidenceList title="Show conflicting evidence" items={analysis.conflicting_evidence || []} /></section>
        <section className="analysis-section"><h4>Possible clinical significance</h4><EvidenceList title="Show possible significance" items={analysis.possible_clinical_significance || []} /></section>
        <section className="analysis-section"><h4>Suggested evaluations</h4><EvidenceList title="Show clinician considerations" items={analysis.suggested_evaluations || []} /></section>
      </>}
      <section className="analysis-section"><h4>{patientView ? 'Questions you may ask your doctor' : 'Doctor follow-up questions'}</h4><EvidenceList items={analysis.doctor_follow_up_questions || []} patientView={patientView} /></section>
      <section className="analysis-section"><h4>Uncertainty and missing information</h4><EvidenceList items={analysis.uncertainty_and_missing_information || []} patientView={patientView} /></section>
      {patientView && <div className="notice info">This explanation is based only on the extracted report. It is not a diagnosis and does not replace advice from your healthcare professional.</div>}
      {!patientView && knowledgeSources.length > 0 && <section className="analysis-section"><h4>Relevant knowledge sources</h4><EvidenceList title="Show references" items={knowledgeSources.map((source) => `${source.source || 'Reference'}: ${source.chunk || 'Retrieved reference passage'}${source.score != null ? ` (relevance ${source.score})` : ''}`)} /></section>}
      {!patientView && <p className="clinical-disclaimer">{analysis.clinical_note || 'Decision-support information only; not a diagnosis. Clinician review is required.'}</p>}
    </div>
  );
}

function ReportDetailPage() {
  const { id } = useParams();
  const { session } = useAuth();
  const [report, setReport] = React.useState(null);
  const [loadError, setLoadError] = React.useState('');

  React.useEffect(() => {
    let active = true;
    let timer;
    setLoadError('');

    async function loadReport() {
      try {
        const freshReport = await getReport(id);
        if (!active) return;
        setReport(freshReport);
        if (['pending', 'processing'].includes(freshReport.analysis_status)) {
          timer = window.setTimeout(loadReport, 2000);
        }
      } catch (err) {
        if (active) setLoadError(err.message || 'Unable to load report.');
      }
    }

    loadReport();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [id]);

  if (!report && !loadError) return <PageLoader title="Loading report" />;
  if (!report) return <div className="page-content"><PageHeader title="Report details" /><div className="notice error">{loadError}</div></div>;

  return (
    <div className="page-content">
      <PageHeader title="Report details" subtitle={report.file_name || 'Medical report'} />
      <section className="panel detail-panel">
        <div className="detail-list">
          <div><span>Report ID</span><strong>{report.id}</strong></div>
          <div><span>File name</span><strong>{report.file_name || 'Not provided'}</strong></div>
          <div><span>Type</span><strong>{report.file_type || 'Not provided'}</strong></div>
          <div><span>Status</span><strong>{report.analysis_status || 'pending'}</strong></div>
        </div>

        <div className="analysis-box"><h4>{normalizeRole(session.role) === 'patient' ? 'Your report explanation' : 'Clinical report analysis'}</h4><ReportAnalysisView report={report} patientView={normalizeRole(session.role) === 'patient'} /></div>
      </section>
    </div>
  );
}

function ImagesPage() {
  const { session } = useAuth();
  const { entries, addEntry, updateEntries } = useEntries();
  const [patients, setPatients] = React.useState([]);
  const [selectedPatientId, setSelectedPatientId] = React.useState(localStorage.getItem(STORAGE_KEYS.patientId) || session.patientId || '');
  const [file, setFile] = React.useState(null);
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState('');
  const [status, setStatus] = React.useState('');

  React.useEffect(() => {
    if (normalizeRole(session.role) !== 'doctor') return;
    listDoctorPatients().then((items) => {
      setPatients(items || []);
      if (!selectedPatientId && items?.[0]?.id) setSelectedPatientId(items[0].id);
    }).catch((err) => setError(err.message || 'Unable to load assigned patients.'));
  }, [session.role]);

  async function handleUpload(e) {
    e.preventDefault();
    const patientId = normalizeRole(session.role) === 'doctor' ? selectedPatientId : localStorage.getItem(STORAGE_KEYS.patientId) || session.patientId || '';
    if (!patientId || !file) {
      setError('Create a patient profile and choose a PNG or JPEG image.');
      return;
    }

    let uploadedRecord = null;
    try {
      setLoading(true);
      setError('');
      setStatus('Uploading image');
      const uploaded = await uploadImage({ patientId, file });
      uploadedRecord = uploaded;
      addEntry('images', uploaded);
      setStatus('Running AI model');
      const analysisJob = await analyzeImage(uploaded.id);
      const analyzedRecord = await waitForAnalysis(getImage, uploaded.id, 'X-ray', analysisJob.job_id);
      updateEntries('images', (current) => [analyzedRecord, ...current.filter((item) => item.id !== uploaded.id)]);
      setStatus('Completed');
      setFile(null);
      e.target.reset();
    } catch (err) {
      setStatus(err.analysisRecord?.analysis_status || (uploadedRecord ? 'Check status' : 'Failed'));
      if (err.analysisRecord) {
        updateEntries('images', (current) => [err.analysisRecord, ...current.filter((item) => item.id !== err.analysisRecord.id)]);
      } else if (uploadedRecord) {
        updateEntries('images', (current) => [uploadedRecord, ...current.filter((item) => item.id !== uploadedRecord.id)]);
      }
      setError(err.message || 'X-ray analysis is temporarily unavailable.');
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="page-content">
      <PageHeader title="Medical images" subtitle="Upload chest x-rays and review backend predictions." />
      <div className="two-column-grid">
        <section className="panel">
          <div className="panel-head"><h3>Upload image</h3></div>
          <form onSubmit={handleUpload} className="form-stack">
            <label>
              <span>Patient ID</span>
              {normalizeRole(session.role) === 'doctor' ? <select value={selectedPatientId} onChange={(e) => setSelectedPatientId(e.target.value)} required><option value="">Select an assigned patient</option>{patients.map((patient) => <option key={patient.id} value={patient.id}>{patient.full_name || patient.record_number || patient.id}</option>)}</select> : <input type="text" value={localStorage.getItem(STORAGE_KEYS.patientId) || session.patientId || ''} readOnly />}
            </label>
            <label>
              <span>X-ray file</span>
              <input type="file" accept="image/png,image/jpeg,.png,.jpg,.jpeg" onChange={(e) => setFile(e.target.files?.[0] || null)} required />
            </label>
            {error && <div className="notice error">{error}</div>}
            {status && <div className="notice info">Status: {status}</div>}
            <button className="btn btn-primary" type="submit" disabled={loading}>
              {loading ? <><LoaderCircle className="spinner" size={16} /> Processing...</> : 'Upload and analyze'}
            </button>
          </form>
        </section>

        <section className="panel">
          <div className="panel-head"><h3>Recent images</h3></div>
          {(entries.images || []).length ? (
            <div className="list-stack">
              {(entries.images || []).map((image) => (
                <div className="list-row" key={image.id}>
                  <div>
                    <strong>{image.file_name || 'Chest x-ray'}</strong>
                    <small>{image.analysis_status || 'pending'}</small>
                  </div>
                  <Link to={`/images/${image.id}`} className="muted-link">Open</Link>
                </div>
              ))}
            </div>
          ) : (
            <EmptyState title="No images uploaded yet." description="Upload an x-ray to trigger model inference." />
          )}
        </section>
      </div>
    </div>
  );
}

function ImageAnalysisView({ image, patientView = false }) {
  const result = image?.analysis_result;
  if (!result) return <div className="notice info">No image analysis has been returned yet. The image may still be processing.</div>;
  if (result.status === 'failed') return <div className="notice error">{result.message || 'Image analysis failed.'}</div>;
  const probabilities = result.probabilities || {};
  return (
    <div className="report-analysis image-analysis">
      <AnalysisStatus analysis={{ status: image.analysis_status === 'completed' ? 'completed' : result.status, analysis_mode: 'model_inference', llm_status: result.model_status }} recordStatus={image.analysis_status} />
      <div className="detail-list">
        <div><span>Model</span><strong>{result.model_architecture || image.model_name || 'DenseNet-121'}</strong></div>
        <div><span>Model version</span><strong>{result.model_version || image.model_version || 'Not recorded'}</strong></div>
        <div><span>Predicted class</span><strong>{result.prediction || 'Not returned'}</strong></div>
        <div><span>Confidence</span><strong>{result.confidence != null ? `${(Number(result.confidence) * 100).toFixed(1)}%` : 'Not returned'}</strong></div>
      </div>
      {Object.keys(probabilities).length > 0 && <section className="analysis-section"><h4>{patientView ? 'Model result details' : 'Class probabilities'}</h4><div className="detail-list">{Object.entries(probabilities).map(([label, score]) => <div key={label}><span>{label}</span><strong>{(Number(score) * 100).toFixed(1)}%</strong></div>)}</div></section>}
      {!patientView && result.training_data_provenance && <p className="soft-note">Training data provenance: {result.training_data_provenance}</p>}
      <p className="clinical-disclaimer">{result.clinical_note || 'AI-generated image observation only; not a confirmed diagnosis or radiology report.'}</p>
    </div>
  );
}

function ImageDetailPage() {
  const { id } = useParams();
  const { session } = useAuth();
  const [image, setImage] = React.useState(null);
  const [loadError, setLoadError] = React.useState('');

  React.useEffect(() => {
    let active = true;
    let timer;
    setLoadError('');

    async function loadImage() {
      try {
        const freshImage = await getImage(id);
        if (!active) return;
        setImage(freshImage);
        if (['pending', 'processing'].includes(freshImage.analysis_status)) {
          timer = window.setTimeout(loadImage, 2000);
        }
      } catch (err) {
        if (active) setLoadError(err.message || 'Unable to load image analysis.');
      }
    }

    loadImage();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [id]);

  if (!image && !loadError) return <PageLoader title="Loading image analysis" />;
  if (!image) return <div className="page-content"><PageHeader title="Image analysis" /><div className="notice error">{loadError}</div></div>;

  return (
    <div className="page-content">
      <PageHeader title="Image analysis" subtitle={image.file_name || 'Medical image'} />
      <section className="panel detail-panel">
        <div className="detail-list">
          <div><span>Image ID</span><strong>{image.id}</strong></div>
          <div><span>File name</span><strong>{image.file_name || 'Not provided'}</strong></div>
          <div><span>Status</span><strong>{image.analysis_status || 'pending'}</strong></div>
        </div>
        <div className="analysis-box"><h4>{normalizeRole(session.role) === 'patient' ? 'Your image explanation' : 'AI-assisted DenseNet-121 output'}</h4><ImageAnalysisView image={image} patientView={normalizeRole(session.role) === 'patient'} /></div>
      </section>
    </div>
  );
}

function ClinicalAssessmentReportView({ caseRecord, patientView = false }) {
  const report = caseRecord?.clinical_report || caseRecord?.support?.clinical_report;
  if (!report) return <div className="notice info">A structured clinical assessment is not available yet. Check the agent statuses for incomplete components.</div>;
  const laboratory = report.laboratory_findings || {};
  const labValues = [...(laboratory.high || []), ...(laboratory.low || []), ...(laboratory.within_reported_range || []), ...(laboratory.unknown || [])];
  const image = report.image_analysis;
  const knowledge = report.relevant_medical_knowledge || [];
  const show = (value) => Array.isArray(value) ? value.length > 0 : Boolean(value);
  return (
    <div className="clinical-assessment-report">
      <AnalysisStatus analysis={{ status: caseRecord.status === 'partial' ? 'partial_analysis' : 'completed', analysis_mode: caseRecord.support?.analysis_mode, llm_status: caseRecord.support?.llm_status }} recordStatus={caseRecord.status} />
      <section className="assessment-section"><h3>{report.title || 'Clinical Assessment Report'}</h3><p>{report.overall_assessment || 'No overall assessment is available.'}</p></section>
      {show(report.presenting_complaints) && <section className="assessment-section"><h4>Presenting Complaints</h4><EvidenceList items={report.presenting_complaints} patientView={patientView} /></section>}
      {(show(report.symptom_duration) || show(report.symptom_severity)) && <section className="assessment-section"><h4>Symptom Duration and Severity</h4><p>{report.symptom_duration || 'Duration not provided'} · {report.symptom_severity || 'Severity not provided'}</p></section>}
      {(show(report.relevant_medical_history) || show(report.medication_history) || show(report.allergies)) && <section className="assessment-section"><h4>Relevant Medical History</h4><p>{report.relevant_medical_history || 'Not provided'}</p><p>Medication history: {report.medication_history || 'Not provided'}</p><p>Allergies: {report.allergies || 'Not provided'}</p></section>}
      {show(report.clinical_observations) && <section className="assessment-section"><h4>Clinical Observations and Vital Signs</h4><p>{report.clinical_observations}</p></section>}
      <section className="assessment-section"><h4>Medical Report Analysis</h4><p>{report.medical_report_analysis || 'No medical report analysis is available.'}</p></section>
      <section className="assessment-section"><h4>Laboratory Findings</h4><LaboratoryResultsTable values={labValues} patientView={patientView} /></section>
      <section className="assessment-section"><h4>X-ray/Image Analysis</h4>{image ? <ImageAnalysisView image={{ analysis_result: image, analysis_status: image.model_status === 'available' ? 'completed' : image.status }} patientView={patientView} /> : <p>Image analysis was not available for this case.</p>}</section>
      {!patientView && <section className="assessment-section"><h4>Relevant Medical Knowledge</h4>{knowledge.length ? <EvidenceList title="Show retrieved sources" items={knowledge.map((item) => `${item.source || 'Reference'}: ${item.chunk || ''}`)} /> : <p>No relevant medical knowledge was retrieved.</p>}</section>}
      <section className="assessment-section"><h4>Integrated Clinical Considerations</h4><EvidenceList items={report.integrated_clinical_considerations || []} patientView={patientView} /></section>
      <section className="assessment-section"><h4>Supporting Evidence</h4><EvidenceList title="Show supporting evidence" items={report.supporting_evidence || []} patientView={patientView} /></section>
      <section className="assessment-section"><h4>Missing Information and Uncertainties</h4><EvidenceList items={report.missing_information_and_uncertainties || []} patientView={patientView} /></section>
      <section className="assessment-section"><h4>Suggested Clinical Review and Follow-up Questions</h4><EvidenceList items={[...(report.suggested_clinical_review || []), ...(report.follow_up_questions || [])]} patientView={patientView} /></section>
      <section className="assessment-section"><h4>Overall Assessment</h4><p>{report.overall_assessment || 'Not available.'}</p></section>
      <section className="assessment-section"><h4>AI Limitations and Clinical Disclaimer</h4><p>{report.limitations_and_disclaimer || 'AI-assisted decision support only; not a diagnosis. Qualified clinical review is required.'}</p></section>
    </div>
  );
}

function CasesPage() {
  const { entries, addEntry } = useEntries();
  const [form, setForm] = React.useState({ patient_id: localStorage.getItem(STORAGE_KEYS.patientId) || '', symptoms: '', medical_history: '{}' });
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState('');

  async function handleCreate(e) {
    e.preventDefault();
    try {
      setLoading(true);
      setError('');
      const payload = {
        patient_id: form.patient_id,
        symptoms: form.symptoms ? form.symptoms.split(/\n|,/) : [],
        medical_history: JSON.parse(form.medical_history || '{}'),
      };
      const created = await createCase(payload);
      addEntry('cases', created);
      setForm({ ...form, symptoms: '', medical_history: '{}' });
    } catch (err) {
      setError(err.message || 'Unable to create the case.');
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="page-content">
      <PageHeader title="Cases" subtitle="Create care cases and review the backend’s multi-agent summary." />
      <div className="two-column-grid">
        <section className="panel">
          <div className="panel-head"><h3>Create case</h3></div>
          <form onSubmit={handleCreate} className="form-stack">
            <label>
              <span>Patient ID</span>
              <input type="text" value={form.patient_id} onChange={(e) => setForm({ ...form, patient_id: e.target.value })} required />
            </label>
            <label>
              <span>Symptoms</span>
              <textarea rows={4} value={form.symptoms} onChange={(e) => setForm({ ...form, symptoms: e.target.value })} placeholder="Shortness of breath, fever, cough" />
            </label>
            <label>
              <span>Medical history JSON</span>
              <textarea rows={4} value={form.medical_history} onChange={(e) => setForm({ ...form, medical_history: e.target.value })} placeholder='{"diabetes": true}' />
            </label>
            {error && <div className="notice error">{error}</div>}
            <button className="btn btn-primary" type="submit" disabled={loading}>
              {loading ? <><LoaderCircle className="spinner" size={16} /> Creating...</> : 'Create case'}
            </button>
          </form>
        </section>

        <section className="panel">
          <div className="panel-head"><h3>Recent cases</h3></div>
          {(entries.cases || []).length ? (
            <div className="list-stack">
              {(entries.cases || []).map((item) => (
                <div className="list-row" key={item.id}>
                  <div>
                    <strong>{item.status || 'New case'}</strong>
                    <small>{item.patient_id}</small>
                  </div>
                  <Link to={`/cases/${item.id}`} className="muted-link">Open</Link>
                </div>
              ))}
            </div>
          ) : (
            <EmptyState title="No cases created yet." description="Create the first care case to trigger the orchestrator." />
          )}
        </section>
      </div>
    </div>
  );
}

function CaseDetailPage() {
  const { id } = useParams();
  const { session } = useAuth();
  const patientView = normalizeRole(session.role) === 'patient';
  const [caseEntry, setCaseEntry] = React.useState(null);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState('');

  React.useEffect(() => {
    getCase(id)
      .then((record) => setCaseEntry(record))
      .catch((err) => setError(err.message || 'Unable to load case details.'))
      .finally(() => setLoading(false));
  }, [id]);

  if (loading) return <PageLoader title="Case details" />;
  if (error) return <div className="page-content"><PageHeader title="Case details" /><div className="notice error">{error}</div></div>;
  if (!caseEntry) return <EmptyState title="Case not found." description="The requested case does not exist in the current workspace." />;

  return (
    <div className="page-content">
      <PageHeader title="Case details" subtitle={`Case ${caseEntry.id}`} />
      <section className="panel detail-panel">
        <div className="detail-list">
          <div><span>Case ID</span><strong>{caseEntry.id}</strong></div>
          <div><span>Patient ID</span><strong>{caseEntry.patient_id}</strong></div>
          <div><span>Status</span><strong>{caseEntry.status || 'pending'}</strong></div>
          <div><span>Clinical summary</span><strong>{caseEntry.clinical_summary || 'Not yet generated'}</strong></div>
        </div>
        {caseEntry.status === 'failed' && caseEntry.failure_reason && <div className="notice error">{caseEntry.failure_reason}</div>}
        {caseEntry.workflow_status && <div className="analysis-box"><h4>Agent execution status</h4><div className="detail-list">{Object.entries(caseEntry.workflow_status).map(([agent, status]) => <div key={agent}><span>{agent.replaceAll('_', ' ')}</span><strong>{status}</strong></div>)}</div></div>}
        <div className="analysis-box"><ClinicalAssessmentReportView caseRecord={caseEntry} patientView={patientView} /></div>
        <p className="soft-note">AI-assisted decision support only. These results are not a confirmed diagnosis and require qualified clinical review.</p>
      </section>
    </div>
  );
}

function AIAnalysisPage() {
  const { entries, addEntry } = useEntries();
  const { session } = useAuth();
  const role = normalizeRole(session.role);
  const [patients, setPatients] = React.useState([]);
  const [form, setForm] = React.useState({ patient_id: localStorage.getItem(STORAGE_KEYS.patientId) || '', symptoms: '', symptom_duration: '', symptom_severity: '', medication_history: '', allergies: '', report_id: '', image_id: '', medical_history: '', clinical_observations: '' });
  const [notes, setNotes] = React.useState({ clinical_notes: '', recommendations: '', follow_up_date: '' });
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState('');
  const [result, setResult] = React.useState(null);

  React.useEffect(() => {
    if (role !== 'doctor') return;
    listDoctorPatients().then((items) => {
      setPatients(items || []);
      if (!form.patient_id && items?.[0]?.id) setForm((current) => ({ ...current, patient_id: items[0].id }));
    }).catch(() => {});
  }, [role]);

  async function handleSubmit(e) {
    e.preventDefault();
    try {
      setLoading(true);
      setError('');
      const response = await analyzeOrchestrator({
        patient_id: form.patient_id,
        symptoms: form.symptoms,
        report_id: form.report_id || null,
        image_id: form.image_id || null,
        medical_history: form.medical_history,
        clinical_observations: form.clinical_observations,
        symptom_duration: form.symptom_duration,
        symptom_severity: form.symptom_severity,
        medication_history: form.medication_history,
        allergies: form.allergies,
      });
      const savedCase = await waitForCase(response.case_id, response.job_id);
      setResult(savedCase);
      addEntry('cases', savedCase);
    } catch (err) {
      if (err.caseRecord) {
        setResult(err.caseRecord);
        addEntry('cases', err.caseRecord);
      }
      setError(err.message || 'Unable to complete the analysis.');
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="page-content">
      <PageHeader title="AI-assisted clinical decision support" subtitle="Run the orchestrated workflow using the existing MAHIP backend." />
      <div className="two-column-grid">
        <section className="panel">
          <div className="panel-head"><h3>Run workflow</h3></div>
          <form onSubmit={handleSubmit} className="form-stack">
            <label>
              <span>Patient ID</span>
              {role === 'doctor' && patients.length ? <select value={form.patient_id} onChange={(e) => setForm({ ...form, patient_id: e.target.value })} required><option value="">Select an assigned patient</option>{patients.map((patient) => <option key={patient.id} value={patient.id}>{patient.full_name || patient.record_number || patient.id}</option>)}</select> : <input type="text" value={form.patient_id} onChange={(e) => setForm({ ...form, patient_id: e.target.value })} required />}
            </label>
            <label>
              <span>Symptoms</span>
              <textarea rows={4} value={form.symptoms} onChange={(e) => setForm({ ...form, symptoms: e.target.value })} placeholder="Describe the patient symptoms" required />
            </label>
            <label>
              <span>Symptom duration</span>
              <input type="text" value={form.symptom_duration} onChange={(e) => setForm({ ...form, symptom_duration: e.target.value })} placeholder="For example, 3 days" />
            </label>
            <label>
              <span>Symptom severity</span>
              <input type="text" value={form.symptom_severity} onChange={(e) => setForm({ ...form, symptom_severity: e.target.value })} placeholder="Patient or clinician description" />
            </label>
            <label>
              <span>Relevant medical history</span>
              <textarea rows={3} value={form.medical_history} onChange={(e) => setForm({ ...form, medical_history: e.target.value })} placeholder="Relevant history for this review" />
            </label>
            <label>
              <span>Medication history</span>
              <textarea rows={2} value={form.medication_history} onChange={(e) => setForm({ ...form, medication_history: e.target.value })} />
            </label>
            <label>
              <span>Allergies</span>
              <textarea rows={2} value={form.allergies} onChange={(e) => setForm({ ...form, allergies: e.target.value })} />
            </label>
            <label>
              <span>Clinical observations</span>
              <textarea rows={3} value={form.clinical_observations} onChange={(e) => setForm({ ...form, clinical_observations: e.target.value })} placeholder="Doctor-entered observations" />
            </label>
            <label>
              <span>Report ID (optional)</span>
              <input type="text" value={form.report_id} onChange={(e) => setForm({ ...form, report_id: e.target.value })} placeholder="Use a report created in this session" />
            </label>
            <label>
              <span>Image ID (optional)</span>
              <input type="text" value={form.image_id} onChange={(e) => setForm({ ...form, image_id: e.target.value })} placeholder="Use an uploaded image" />
            </label>
            {error && <div className="notice error">{error}</div>}
            <button className="btn btn-primary" type="submit" disabled={loading}>
              {loading ? <><LoaderCircle className="spinner" size={16} /> Running analysis...</> : 'Analyze case'}
            </button>
          </form>
        </section>

        <section className="panel">
          <div className="panel-head"><h3>Workflow output</h3></div>
          {result ? (
            <div className="analysis-box">
              <ClinicalAssessmentReportView caseRecord={result} patientView={role === 'patient'} />
              {role === 'doctor' && result.case_id && <form className="form-stack" onSubmit={async (event) => { event.preventDefault(); try { await createConsultation(form.patient_id, { symptoms: form.symptoms, ...notes, case_id: result.case_id }); setNotes({ clinical_notes: '', recommendations: '', follow_up_date: '' }); } catch (err) { setError(err.message || 'Unable to save consultation.'); } }}>
                <h4>Save doctor review</h4>
                <label><span>Clinical notes</span><textarea rows={3} value={notes.clinical_notes} onChange={(e) => setNotes({ ...notes, clinical_notes: e.target.value })} required /></label>
                <label><span>Recommendations</span><textarea rows={3} value={notes.recommendations} onChange={(e) => setNotes({ ...notes, recommendations: e.target.value })} /></label>
                <label><span>Follow-up date</span><input type="date" value={notes.follow_up_date} onChange={(e) => setNotes({ ...notes, follow_up_date: e.target.value })} /></label>
                <button className="btn btn-secondary" type="submit">Save consultation</button>
              </form>}
            </div>
          ) : (
            <EmptyState title="No workflow result yet." description="Run the orchestrator to unlock the patient, report, image, and diagnosis support flow." />
          )}
        </section>
      </div>
    </div>
  );
}

function KnowledgePage() {
  const [query, setQuery] = React.useState('');
  const [results, setResults] = React.useState([]);
  const [answer, setAnswer] = React.useState('');
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState('');

  async function handleSearch(e) {
    e.preventDefault();
    const normalizedQuery = query.trim();
    if (normalizedQuery.length < 3) {
      setError('Enter at least 3 characters for a knowledge search.');
      setResults([]);
      setAnswer('');
      return;
    }
    setLoading(true);
    setError('');
    setResults([]);
    setAnswer('');

    try {
      const response = await searchKnowledge(normalizedQuery, 5);
      setResults(response.knowledge || response.results || response.documents || []);
      setAnswer(response.answer || '');
    } catch (err) {
      setError(err.message || 'Unable to retrieve knowledge at this time.');
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="page-content">
      <PageHeader title="Knowledge assistant" subtitle="Ask a medical knowledge question using the MAHIP RAG agent." />
      <section className="panel">
        <form onSubmit={handleSearch} className="search-form">
          <input type="text" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Ask a medical knowledge question..." required />
          <button className="btn btn-primary" type="submit" disabled={loading}>
            {loading ? <><LoaderCircle className="spinner" size={16} /> Searching...</> : 'Search'}
          </button>
        </form>

        {error && <div className={`notice ${results.length ? 'info' : 'error'}`}>{error}</div>}
        {answer && <div className="notice info">{answer}</div>}

        {results.length ? (
          <div className="list-stack recommendation-list">
            {results.map((item, idx) => (
              <article className="result-card" key={`${item.source || 'result'}-${idx}`}>
                <div className="result-header">
                  <strong>{item.title || 'Relevant knowledge'}</strong>
                  <span className="tag">Relevance {item.score || item.relevance || 'n/a'}</span>
                </div>
                <p>{item.content || item.summary || item.text || 'No excerpt available.'}</p>
                <div className="meta-row">
                  <span>{item.source || 'Clinical knowledge'}</span>
                  <span>{item.clinical_note || 'Clinical note available'}</span>
                </div>
              </article>
            ))}
          </div>
        ) : (
          <EmptyState title="No search results yet." description="Ask a clinical question to retrieve context from the MAHIP knowledge base." />
        )}
      </section>
    </div>
  );
}

function AgentActivityPage() {
  const [caseId, setCaseId] = React.useState('');
  const [logs, setLogs] = React.useState([]);
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState('');

  async function loadLogs() {
    if (!caseId) {
      setError('Enter a case ID to inspect logs.');
      return;
    }

    try {
      setLoading(true);
      setError('');
      const response = await getAgentLogs(caseId);
      setLogs(response || []);
    } catch (err) {
      setError(err.message || 'Unable to load agent activity.');
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="page-content">
      <PageHeader title="Agent monitoring" subtitle="Review agent execution logs for a case." />
      <section className="panel">
        <div className="search-form compact-form">
          <input type="text" value={caseId} onChange={(e) => setCaseId(e.target.value)} placeholder="Case ID" />
          <button className="btn btn-primary" type="button" onClick={loadLogs} disabled={loading}>
            {loading ? <><LoaderCircle className="spinner" size={16} /> Loading...</> : 'View logs'}
          </button>
        </div>

        {error && <div className="notice error">{error}</div>}

        {logs.length ? (
          <div className="list-stack">
            {logs.map((log) => (
              <div className="list-row log-row" key={log.id || `${log.case_id}-${log.agent_name}-${log.created_at}`}>
                <div>
                  <strong>{log.agent_name || 'Agent'}</strong>
                  <small>{log.case_id}</small>
                </div>
                <div className="log-meta">
                  <span className="tag">{log.status || 'success'}</span>
                  <span>{log.execution_time_ms || 0} ms</span>
                  <span>{log.created_at || 'Timestamp unavailable'}</span>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <EmptyState title="No agent logs yet." description="Run a case analysis to populate monitoring activity." />
        )}
      </section>
    </div>
  );
}

function AdminPage() {
  const { session } = useAuth();
  const [stats, setStats] = React.useState({ patients: 0, doctors: 0, pending_doctors: 0, approved_doctors: 0, rejected_doctors: 0 });
  const [applications, setApplications] = React.useState([]);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState('');

  async function loadAdminData() {
    try {
      setLoading(true);
      setError('');
      const dashboardPayload = await apiRequest('/admin/dashboard', { requireAuth: true });
      setStats(dashboardPayload.stats || { patients: 0, doctors: 0, pending_doctors: 0, approved_doctors: 0, rejected_doctors: 0 });

      const doctorListPayload = await apiRequest('/admin/doctors', { requireAuth: true });
      setApplications(Array.isArray(doctorListPayload) ? doctorListPayload : []);
    } catch (err) {
      setError(err.message || 'Unable to load the admin dashboard.');
    } finally {
      setLoading(false);
    }
  }

  React.useEffect(() => {
    if (session.accessToken) loadAdminData();
  }, [session.accessToken]);

  async function updateStatus(doctorId, decision) {
    try {
      const payload = await apiRequest(`/admin/doctors/${doctorId}/review`, {
        method: 'POST',
        body: { decision, notes: `${decision} via admin dashboard.` },
        requireAuth: true,
      });
      setApplications((current) => current.map((item) => item.id === doctorId ? { ...item, verification_status: decision, is_available: decision === 'approved' } : item));
      setStats((current) => ({ ...current, pending_doctors: Math.max(0, current.pending_doctors - 1), approved_doctors: current.approved_doctors + (decision === 'approved' ? 1 : 0), rejected_doctors: current.rejected_doctors + (decision === 'rejected' ? 1 : 0) }));
    } catch (err) {
      setError(err.message || 'Unable to update doctor verification.');
    }
  }

  if (loading) return <PageLoader title="Admin dashboard" />;

  return (
    <div className="page-content">
      <PageHeader title="Admin dashboard" subtitle="Review platform activity and doctor verification status." />
      {error && <div className="notice error">{error}</div>}
      <div className="stats-grid">
        <div className="stat-card navy"><span>Total patients</span><strong>{stats.patients}</strong></div>
        <div className="stat-card navy"><span>Total doctors</span><strong>{stats.doctors}</strong></div>
        <div className="stat-card teal"><span>Pending</span><strong>{stats.pending_doctors}</strong></div>
        <div className="stat-card green"><span>Approved</span><strong>{stats.approved_doctors}</strong></div>
        <div className="stat-card orange"><span>Rejected</span><strong>{stats.rejected_doctors}</strong></div>
      </div>

      <section className="panel">
        <div className="panel-head">
          <div>
            <h3>Doctor verification queue</h3>
            <p className="muted-text">Review professional details and approve or reject pending applications.</p>
          </div>
          <button type="button" className="btn btn-ghost" onClick={loadAdminData} disabled={loading}>
            Refresh
          </button>
        </div>
        {applications.length ? (
          <div className="list-stack">
            {applications.map((application) => (
              <div className="list-row admin-doctor-row" key={application.id}>
                <div>
                  <strong>{application.full_name || 'Doctor'}</strong>
                  <small>{application.email} · {application.specialization || 'Specialization pending'}</small>
                  <div className="admin-doctor-details">
                    <span>Qualification: {application.qualification || 'Not provided'}</span>
                    <span>Experience: {application.experience_years ?? 'Not provided'} years</span>
                    <span>License: {application.license_number || 'Not provided'}</span>
                    <span>Consultation fee: {application.consultation_fee ?? 'Not provided'}</span>
                    <span>Availability: {application.is_available ? 'Available' : 'Unavailable'}</span>
                    <span>Status: {application.verification_status || 'pending'}</span>
                  </div>
                  {application.bio && <p className="admin-doctor-bio">{application.bio}</p>}
                </div>
                {application.verification_status === 'pending' && (
                  <div className="inline-actions">
                    <button type="button" className="btn btn-secondary" onClick={() => updateStatus(application.id, 'approved')}>Approve</button>
                    <button type="button" className="btn btn-ghost" onClick={() => updateStatus(application.id, 'rejected')}>Reject</button>
                  </div>
                )}
              </div>
            ))}
          </div>
        ) : (
          <EmptyState title="No doctor applications" description="Doctor verification requests will appear here when available." />
        )}
      </section>
    </div>
  );
}

function SettingsPage() {
  const { session } = useAuth();
  return (
    <div className="page-content">
      <PageHeader title="Settings" subtitle="Session and application configuration." />
      <section className="panel detail-panel">
        <div className="detail-list">
          <div><span>User ID</span><strong>{session.userId || 'Not available'}</strong></div>
          <div><span>Role</span><strong>{session.role || 'patient'}</strong></div>
          <div><span>Access token</span><strong>{session.accessToken ? 'Present' : 'Not present'}</strong></div>
          <div><span>Refresh token</span><strong>{session.refreshToken ? 'Present' : 'Not present'}</strong></div>
        </div>
      </section>
    </div>
  );
}

function PageHeader({ title, subtitle }) {
  return (
    <header className="page-header">
      <div>
        <p className="eyebrow">MAHIP</p>
        <h2>{title}</h2>
      </div>
      {subtitle && <p className="muted-text">{subtitle}</p>}
    </header>
  );
}

function EmptyState({ title, description, action }) {
  return (
    <div className="empty-state">
      <div className="empty-icon"><CircleAlert size={20} /></div>
      <h4>{title}</h4>
      <p>{description}</p>
      {action && (
        <Link to={action.to} className="btn btn-primary">
          {action.label}
        </Link>
      )}
    </div>
  );
}

function PageLoader({ title }) {
  return (
    <div className="page-content">
      <PageHeader title={title} subtitle="Loading data from the MAHIP backend." />
      <div className="loader-panel">
        <LoaderCircle className="spinner large" size={30} />
      </div>
    </div>
  );
}

function App() {
  return (
    <AuthProvider>
      <EntriesProvider>
        <BrowserRouter>
          <Routes>
              <Route path="/" element={<LandingPage />} />
              <Route path="/admin/*" element={<AdminPortal />} />
              <Route path="/login" element={<PublicOnlyRoute><LoginPage /></PublicOnlyRoute>} />
              <Route path="/signup" element={<PublicOnlyRoute><SignupPage /></PublicOnlyRoute>} />
              <Route path="/auth/callback" element={<AuthCallbackPage />} />
            <Route path="/*" element={<ProtectedRoute><AppLayout /></ProtectedRoute>} />
          </Routes>
        </BrowserRouter>
      </EntriesProvider>
    </AuthProvider>
  );
}

createRoot(document.getElementById('root')).render(<App />);
