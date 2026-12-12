import { act, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider, useAuth } from './AuthContext';
import { clearSession, saveSession, type AuthSession } from './storage';

const { mockedRefreshToken, mockedCreatePkcePair, mockedBuildAuthorizeUrl, mockedDecodeJwt } = vi.hoisted(() => ({
  mockedRefreshToken: vi.fn(),
  mockedCreatePkcePair: vi.fn(),
  mockedBuildAuthorizeUrl: vi.fn(),
  mockedDecodeJwt: vi.fn(),
}));

vi.mock('./oidc', () => ({
  oidcConfigFromEnv: () => ({ issuer: '/auth/realms/cryptoscope', clientId: 'client' }),
  refreshToken: mockedRefreshToken,
  createPkcePair: mockedCreatePkcePair,
  buildAuthorizeUrl: mockedBuildAuthorizeUrl,
  decodeJwt: mockedDecodeJwt,
  rolesFromToken: () => [],
}));

function Probe() {
  const auth = useAuth();
  return <div>
    <span>{auth.status}</span>
    <span>{auth.user.username}</span>
    <span>{auth.token}</span>
    <button onClick={auth.loginDemo}>Demo</button>
    <button onClick={auth.logout}>Logout</button>
  </div>;
}

const validSession: AuthSession = {
  accessToken: 'access', refreshToken: null, expiresAt: Date.now() + 60_000,
  idToken: null, username: 'mira',
};

beforeEach(() => {
  sessionStorage.clear();
  clearSession();
  mockedRefreshToken.mockReset();
  mockedCreatePkcePair.mockReset().mockResolvedValue({ verifier: 'verifier', challenge: 'challenge' });
  mockedBuildAuthorizeUrl.mockReset().mockReturnValue('https://issuer.example/auth');
  mockedDecodeJwt.mockReset().mockReturnValue({ preferred_username: 'mira' });
});

describe('AuthProvider', () => {
  it('restores a valid stored session', async () => {
    saveSession(validSession);
    render(<AuthProvider><Probe /></AuthProvider>);
    expect(await screen.findByText('authenticated')).toBeInTheDocument();
    expect(screen.getByText('mira')).toBeInTheDocument();
    expect(screen.getByText('access')).toBeInTheDocument();
  });

  it('refreshes an expired session and stays authenticated', async () => {
    saveSession({ ...validSession, expiresAt: Date.now() - 1000, refreshToken: 'refresh' });
    mockedRefreshToken.mockResolvedValue({ access_token: 'renewed', refresh_token: 'rotated', expires_in: 3600 });
    render(<AuthProvider><Probe /></AuthProvider>);
    expect(await screen.findByText('renewed')).toBeInTheDocument();
    expect(mockedRefreshToken).toHaveBeenCalledWith(expect.anything(), 'refresh');
    expect(screen.getByText('authenticated')).toBeInTheDocument();
  });

  it('clears a session when refresh fails', async () => {
    saveSession({ ...validSession, expiresAt: Date.now() - 1000, refreshToken: 'dead' });
    mockedRefreshToken.mockRejectedValue(new Error('refresh rejected'));
    render(<AuthProvider><Probe /></AuthProvider>);
    expect(await screen.findByText('unauthenticated')).toBeInTheDocument();
    expect(sessionStorage.getItem('cryptoscope.auth.access_token')).toBeNull();
  });

  it('creates an eight-hour local demo session', async () => {
    render(<AuthProvider><Probe /></AuthProvider>);
    await screen.findByText('unauthenticated');
    const before = Date.now();
    act(() => screen.getByRole('button', { name: 'Demo' }).click());
    expect(await screen.findByText('authenticated')).toBeInTheDocument();
    expect(screen.getByText('demo')).toBeInTheDocument();
    const expiresAt = Number(sessionStorage.getItem('cryptoscope.auth.expires_at'));
    expect(expiresAt).toBeGreaterThanOrEqual(before + 8 * 60 * 60 * 1000);
  });
});

describe('AuthProvider login and logout', () => {
  function LoginProbe() {
    const auth = useAuth();
    return (
      <div>
        <span>{auth.status}</span>
        <button onClick={() => auth.login('/dashboard')}>Login</button>
        <button onClick={auth.logout}>Logout</button>
      </div>
    );
  }

  it('starts the PKCE redirect and remembers where to return', async () => {
    const assign = vi.fn();
    const original = window.location;
    Object.defineProperty(window, 'location', {
      configurable: true,
      value: { origin: 'http://localhost:3000', assign },
    });
    try {
      render(<AuthProvider><LoginProbe /></AuthProvider>);
      await screen.findByText('unauthenticated');

      await act(async () => screen.getByRole('button', { name: 'Login' }).click());

      expect(sessionStorage.getItem('cryptoscope.auth.pkce_verifier')).toBe('verifier');
      expect(sessionStorage.getItem('cryptoscope.auth.return_to')).toBe('/dashboard');
      expect(sessionStorage.getItem('cryptoscope.auth.oauth_state')).toMatch(/^[0-9a-f]{48}$/);
      expect(mockedBuildAuthorizeUrl).toHaveBeenCalledWith(
        expect.objectContaining({ clientId: 'client' }),
        'challenge',
        expect.any(String),
        'http://localhost:3000/callback',
      );
      expect(assign).toHaveBeenCalledWith('https://issuer.example/auth');
    } finally {
      Object.defineProperty(window, 'location', { configurable: true, value: original });
    }
  });

  it('logs out an expired session that has no refresh token', async () => {
    saveSession({ ...validSession, expiresAt: Date.now() - 1000, refreshToken: null });
    render(<AuthProvider><Probe /></AuthProvider>);

    expect(await screen.findByText('unauthenticated')).toBeInTheDocument();
    expect(mockedRefreshToken).not.toHaveBeenCalled();
  });

  it('redirects to the identity provider logout when an id token exists', async () => {
    const assign = vi.fn();
    const original = window.location;
    Object.defineProperty(window, 'location', {
      configurable: true,
      value: { origin: 'http://localhost:3000', assign },
    });
    try {
      saveSession({ ...validSession, idToken: 'id-token' });
      render(<AuthProvider><LoginProbe /></AuthProvider>);
      await screen.findByText('authenticated');

      act(() => screen.getByRole('button', { name: 'Logout' }).click());

      expect(assign).toHaveBeenCalledTimes(1);
      expect(String(assign.mock.calls[0][0])).toContain('/protocol/openid-connect/logout');
      expect(String(assign.mock.calls[0][0])).toContain('id_token_hint=id-token');
    } finally {
      Object.defineProperty(window, 'location', { configurable: true, value: original });
    }
  });
});
