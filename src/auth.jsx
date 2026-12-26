import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { Auth0Provider, useAuth0 } from '@auth0/auth0-react';

/**
 * Sign-in for the device pages. The flasher works without it.
 * Settings come from the server (/api/config), so the same build runs in
 * production (Auth0) and locally (AUTH_MODE=dev, X-Dev-User header).
 */
const AuthContext = createContext({ available: false });
export const useAuth = () => useContext(AuthContext);

export function AuthProvider({ children }) {
  const [config, setConfig] = useState(undefined); // undefined = loading, null = no backend
  useEffect(() => {
    fetch('api/config').then((r) => (r.ok ? r.json() : null)).then(setConfig).catch(() => setConfig(null));
  }, []);

  if (config === undefined) return <AuthContext.Provider value={{ available: false, loading: true }}>{children}</AuthContext.Provider>;
  if (!config) return <AuthContext.Provider value={{ available: false }}>{children}</AuthContext.Provider>;
  if (config.authMode === 'dev') return <DevAuth devEmail={config.devUserEmail} config={config}>{children}</DevAuth>;
  return (
    <Auth0Provider
      domain={config.auth0Domain}
      clientId={config.auth0ClientId}
      authorizationParams={{ redirect_uri: window.location.origin + window.location.pathname, audience: config.audience }}
      cacheLocation="memory"
      useRefreshTokens
      onRedirectCallback={() => window.history.replaceState({}, '', `${window.location.pathname}#/devices`)}
    >
      <Auth0Bridge config={config}>{children}</Auth0Bridge>
    </Auth0Provider>
  );
}

function Auth0Bridge({ config, children }) {
  const { isAuthenticated, isLoading, user, error, loginWithRedirect, logout, getAccessTokenSilently } = useAuth0();
  // Auth0 sends sign-in errors back as ?error=…&error_description=…: keep the
  // text for the page, then clean the address so a reload doesn't repeat it.
  const [signInError] = useState(() => new URLSearchParams(window.location.search).get('error_description'));
  useEffect(() => {
    if (!isLoading && window.location.search.includes('error=')) {
      window.history.replaceState({}, '', `${window.location.pathname}#/devices`);
    }
  }, [isLoading]);
  const value = useMemo(() => ({
    available: true,
    config,
    error: signInError || error?.message || null,
    loading: isLoading,
    signedIn: isAuthenticated,
    user: user ? { name: user.name || user.email, email: user.email } : null,
    login: () => loginWithRedirect(),
    logout: () => logout({ logoutParams: { returnTo: window.location.origin + window.location.pathname } }),
    headers: async () => ({ Authorization: `Bearer ${await getAccessTokenSilently()}` }),
  }), [config, signInError, error, isAuthenticated, isLoading, user, loginWithRedirect, logout, getAccessTokenSilently]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

function DevAuth({ devEmail, config, children }) {
  const [email, setEmail] = useState(() => localStorage.getItem('eink.devUser') || '');
  // Dev mode: the backend trusts X-Dev-User, so "signing in" just picks an email.
  const login = useCallback(() => {
    const e = devEmail || 'me@example.com';
    localStorage.setItem('eink.devUser', e);
    setEmail(e);
  }, [devEmail]);
  const value = useMemo(() => ({
    available: true, config, loading: false, dev: true, signedIn: !!email,
    user: email ? { name: email, email } : null,
    login,
    logout: () => { localStorage.removeItem('eink.devUser'); setEmail(''); },
    headers: async () => ({ 'X-Dev-User': email }),
  }), [config, email, login]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

/** fetch for the signed-in API: JSON in and out (or a `file` in, a `blob` out), errors carry the server's detail. */
export function useApi() {
  const { headers } = useAuth();
  return useCallback(async (path, { method = 'GET', body, file, blob } = {}) => {
    const res = await fetch(`api/${path}`, {
      method,
      headers: { ...(await headers()), ...(body ? { 'Content-Type': 'application/json' } : {}),
        ...(file ? { 'Content-Type': 'application/epub+zip', 'X-File-Name': encodeURIComponent(file.name) } : {}) },
      body: file || (body ? JSON.stringify(body) : undefined),
    });
    if (res.status === 204) return null;
    if (blob && res.ok) return res.blob();
    const data = await res.json().catch(() => null);
    if (!res.ok) {
      const d = data?.detail;
      throw new Error(typeof d === 'string' ? d : Array.isArray(d) ? d.map((x) => x.msg).join('; ') : `Error ${res.status}`);
    }
    return data;
  }, [headers]);
}
