/**
 * NesaMate - Login & Daftar Akun (Google OAuth + Gmail Password)
 * Mendukung:
 * 1. Tombol "Masuk dengan Google" (Supabase OAuth) + Popup Mini Nama Panggilan untuk akun baru
 * 2. Form Login & Daftar Akun Gmail via backend (/api/auth/login, /api/auth/register)
 */

class NesaAuthManager {
  constructor() {
    this.user = null;
    this.visitorId = Number(localStorage.getItem('nesamate_visitor_id')) || null;
    this.needsNicknameSetup = false;
    this._afterNicknameCallback = null;
    this.supabase = null;
    this.googleReady = false;
    this.apiBase = (window.location.hostname === '127.0.0.1' || window.location.hostname === 'localhost')
      ? 'http://127.0.0.1:8000/api'
      : '/api';
  }

  async init() {
    this.bindUI();
    const saved = this.loadSavedSession();
    if (saved) {
      this.applySignedInUser(saved);
    } else {
      this.clearSignedInUI();
    }

    await this.initGoogleOAuth();
  }

  async initGoogleOAuth() {
    try {
      const res = await fetch(`${this.apiBase}/config/public`);
      if (!res.ok) return;
      const cfg = await res.json();
      if (cfg.supabase_url && cfg.supabase_anon_key && window.supabase && typeof window.supabase.createClient === 'function') {
        this.supabase = window.supabase.createClient(cfg.supabase_url, cfg.supabase_anon_key);
        this.googleReady = true;

        // Tangani sesi balik setelah redirect Google OAuth
        const { data } = await this.supabase.auth.getSession();
        const session = data && data.session;
        if (session && session.access_token) {
          const isOAuthReturn = window.location.hash.includes('access_token=') || window.location.search.includes('code=');
          const alreadySynced = this.user && this.user.user_id === session.user?.id && !isOAuthReturn;
          if (!alreadySynced) {
            await this.syncOAuthSession(session.access_token);
          }
          // Bersihkan hash/query OAuth di URL agar rapi
          if (isOAuthReturn && window.history && typeof window.history.replaceState === 'function') {
            window.history.replaceState({}, document.title, window.location.pathname);
          }
        }
      }
    } catch (err) {
      console.warn('[NesaMate Auth] Konfigurasi Google OAuth belum aktif:', err);
    }
  }

  loadSavedSession() {
    try {
      const raw = localStorage.getItem('nesamate_auth_user');
      return raw ? JSON.parse(raw) : null;
    } catch (e) {
      return null;
    }
  }

  bindUI() {
    const tabLogin = document.getElementById('tab-auth-login');
    const tabRegister = document.getElementById('tab-auth-register');
    const loginForm = document.getElementById('form-auth-login');
    const registerForm = document.getElementById('form-auth-register');
    const logoutBtn = document.getElementById('btn-auth-logout');
    const googleBtn = document.getElementById('btn-auth-google');
    const editNickBtn = document.getElementById('btn-edit-nickname');
    const nicknameForm = document.getElementById('form-nickname-setup');
    const nicknameBackdrop = document.getElementById('nickname-modal-backdrop');

    if (tabLogin) tabLogin.addEventListener('click', () => this.switchMode('login'));
    if (tabRegister) tabRegister.addEventListener('click', () => this.switchMode('register'));
    if (loginForm) loginForm.addEventListener('submit', (e) => this.handleLogin(e));
    if (registerForm) registerForm.addEventListener('submit', (e) => this.handleRegister(e));
    if (logoutBtn) logoutBtn.addEventListener('click', () => this.signOut());
    if (googleBtn) googleBtn.addEventListener('click', () => this.handleGoogleLogin());
    if (editNickBtn) editNickBtn.addEventListener('click', () => this.openNicknameModal(null, true));
    if (nicknameForm) nicknameForm.addEventListener('submit', (e) => this.handleSaveNickname(e));
    if (nicknameBackdrop) {
      nicknameBackdrop.addEventListener('click', () => {
        if (!this.needsNicknameSetup) {
          this.closeNicknameModal();
        }
      });
    }
  }

  switchMode(mode, statusMsg = '', statusType = 'info') {
    const tabLogin = document.getElementById('tab-auth-login');
    const tabRegister = document.getElementById('tab-auth-register');
    const panelLogin = document.getElementById('form-auth-login');
    const panelRegister = document.getElementById('form-auth-register');

    const isRegister = mode === 'register';
    if (tabLogin) tabLogin.classList.toggle('is-active', !isRegister);
    if (tabRegister) tabRegister.classList.toggle('is-active', isRegister);
    if (panelLogin) panelLogin.classList.toggle('is-active', !isRegister);
    if (panelRegister) panelRegister.classList.toggle('is-active', isRegister);

    if (statusMsg) {
      this.setStatus(statusMsg, statusType);
    } else {
      this.clearStatus();
    }
  }

  setStatus(msg, type = 'info') {
    const el = document.getElementById('auth-status-msg');
    if (!el) return;
    el.textContent = msg;
    el.className = `auth-status-msg is-${type}`;
  }

  clearStatus() {
    const el = document.getElementById('auth-status-msg');
    if (!el) return;
    el.textContent = '';
    el.className = 'auth-status-msg';
  }

  async handleGoogleLogin() {
    if (!this.googleReady || !this.supabase) {
      this.setStatus(
        'Login Google belum aktif (SUPABASE_ANON_KEY belum diset di server). Silakan masuk pakai form Gmail di bawah.',
        'info'
      );
      return;
    }

    const googleBtn = document.getElementById('btn-auth-google');
    if (googleBtn) googleBtn.disabled = true;
    this.setStatus('Mengarahkan ke halaman login Google...', 'info');

    try {
      const redirectTo = window.location.origin + window.location.pathname;
      const { error } = await this.supabase.auth.signInWithOAuth({
        provider: 'google',
        options: { redirectTo }
      });
      if (error) {
        this.setStatus(error.message || 'Gagal membuka login Google.', 'error');
        if (googleBtn) googleBtn.disabled = false;
      }
    } catch (err) {
      this.setStatus(`Gagal login Google: ${err.message}`, 'error');
      if (googleBtn) googleBtn.disabled = false;
    }
  }

  async syncOAuthSession(accessToken) {
    try {
      const res = await fetch(`${this.apiBase}/auth/oauth-sync`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ access_token: accessToken })
      });
      const rawText = await res.text();
      let data = {};
      try {
        data = rawText ? JSON.parse(rawText) : {};
      } catch (_) {
        data = { detail: rawText ? rawText.slice(0, 180) : `HTTP ${res.status}` };
      }
      if (!res.ok) {
        this.setStatus(data.detail || 'Gagal menyinkronkan akun Google.', 'error');
        return;
      }

      this.needsNicknameSetup = Boolean(data.needs_nickname);
      this.saveAndApplySession(data);

      if (this.needsNicknameSetup) {
        this.openNicknameModal();
      }
    } catch (err) {
      this.setStatus(`Gagal menyinkronkan akun Google: ${err.message}`, 'error');
    }
  }

  openNicknameModal(onDoneCallback = null, allowEmptyReset = false) {
    this._afterNicknameCallback = typeof onDoneCallback === 'function' ? onDoneCallback : null;
    const modal = document.getElementById('nickname-setup-modal');
    const input = document.getElementById('input-setup-nickname');
    if (!modal) return;

    if (input) {
      const currentNick = (this.user && this.user.nickname) || '';
      input.value = allowEmptyReset ? currentNick : currentNick;
      setTimeout(() => {
        input.focus();
        input.select();
      }, 80);
    }
    modal.classList.add('is-open');
    modal.setAttribute('aria-hidden', 'false');
  }

  closeNicknameModal() {
    const modal = document.getElementById('nickname-setup-modal');
    if (!modal) return;
    modal.classList.remove('is-open');
    modal.setAttribute('aria-hidden', 'true');
  }

  async handleSaveNickname(e) {
    e.preventDefault();
    const input = document.getElementById('input-setup-nickname');
    const btn = document.getElementById('btn-save-nickname');
    const rawNick = (input?.value || '').trim().slice(0, 25);

    if (!rawNick) {
      if (input) input.focus();
      return;
    }

    if (btn) btn.disabled = true;
    try {
      const payload = {
        nickname: rawNick,
        access_token: (this.user && this.user.access_token) || null,
        user_id: (this.user && this.user.user_id) || null,
        visitor_id: this.visitorId || (this.user && this.user.visitor_id) || null
      };

      const res = await fetch(`${this.apiBase}/auth/nickname`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      if (!res.ok) {
        alert(data.detail || 'Gagal menyimpan nama panggilan.');
        return;
      }

      this.needsNicknameSetup = false;
      const updatedUser = {
        ...(this.user || {}),
        nickname: data.nickname || rawNick,
        visitor_id: data.visitor_id || this.visitorId,
        needs_nickname: false
      };
      this.saveAndApplySession(updatedUser);
      this.closeNicknameModal();

      if (typeof this._afterNicknameCallback === 'function') {
        const cb = this._afterNicknameCallback;
        this._afterNicknameCallback = null;
        cb();
      }
    } catch (err) {
      alert(`Gagal menyimpan nama panggilan: ${err.message}`);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async handleLogin(e) {
    e.preventDefault();
    const email = (document.getElementById('login-email')?.value || '').trim().toLowerCase();
    const password = document.getElementById('login-password')?.value || '';
    const btn = document.getElementById('btn-auth-login');

    if (!email || !password) {
      return this.setStatus('Masukkan email dan password terlebih dahulu.', 'error');
    }

    if (btn) btn.disabled = true;
    this.clearStatus();

    try {
      const res = await fetch(`${this.apiBase}/auth/login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email, password })
      });
      const data = await res.json();

      if (res.status === 404) {
        const regEmail = document.getElementById('reg-email');
        const regPass = document.getElementById('reg-password');
        if (regEmail) regEmail.value = email;
        if (regPass) regPass.value = password;
        this.switchMode(
          'register',
          'Akun belum terdaftar! Silakan lengkapi nama panggilan untuk daftar akun baru.',
          'info'
        );
        return;
      }

      if (!res.ok) {
        return this.setStatus(data.detail || 'Password salah atau gagal masuk.', 'error');
      }

      this.needsNicknameSetup = false;
      this.saveAndApplySession(data);
    } catch (err) {
      this.setStatus(`Gagal terhubung ke server: ${err.message}`, 'error');
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async handleRegister(e) {
    e.preventDefault();
    const email = (document.getElementById('reg-email')?.value || '').trim().toLowerCase();
    const nickname = (document.getElementById('reg-nickname')?.value || '').trim();
    const password = document.getElementById('reg-password')?.value || '';
    const btn = document.getElementById('btn-auth-register');

    if (!email.endsWith('@gmail.com')) {
      return this.setStatus('Daftar akun wajib menggunakan alamat Gmail (@gmail.com).', 'error');
    }
    if (!nickname) {
      return this.setStatus('Masukkan nama panggilanmu.', 'error');
    }
    if (password.length < 6) {
      return this.setStatus('Password minimal 6 karakter.', 'error');
    }

    if (btn) btn.disabled = true;
    this.clearStatus();

    try {
      const regRes = await fetch(`${this.apiBase}/auth/register`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email, nickname, password })
      });
      const regData = await regRes.json();

      if (!regRes.ok) {
        if (regRes.status === 409) {
          const loginEmail = document.getElementById('login-email');
          if (loginEmail) loginEmail.value = email;
          this.switchMode('login', 'Email sudah terdaftar. Silakan masukkan password untuk login.', 'info');
          return;
        }
        return this.setStatus(regData.detail || 'Gagal mendaftar akun.', 'error');
      }

      this.needsNicknameSetup = false;
      this.saveAndApplySession(regData);
    } catch (err) {
      this.setStatus(`Gagal terhubung ke server: ${err.message}`, 'error');
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  saveAndApplySession(data) {
    const userObj = {
      user_id: data.user_id,
      email: data.email,
      nickname: (data.nickname || 'Teman').slice(0, 25),
      visitor_id: data.visitor_id || this.visitorId,
      needs_nickname: Boolean(data.needs_nickname),
      access_token: data.access_token || (this.user && this.user.access_token) || null
    };
    this.needsNicknameSetup = userObj.needs_nickname;
    if (userObj.visitor_id) {
      this.visitorId = userObj.visitor_id;
      localStorage.setItem('nesamate_visitor_id', String(userObj.visitor_id));
    }
    localStorage.setItem('nesamate_auth_user', JSON.stringify(userObj));
    this.applySignedInUser(userObj);
  }

  async signOut() {
    this.user = null;
    this.visitorId = null;
    this.needsNicknameSetup = false;
    this.closeNicknameModal();
    localStorage.removeItem('nesamate_auth_user');
    localStorage.removeItem('nesamate_visitor_id');
    if (this.supabase) {
      try {
        await this.supabase.auth.signOut();
      } catch (err) {
        // Abaikan
      }
    }
    if (window.nesaApp && typeof window.nesaApp.resetChallengeProgressUI === 'function') {
      window.nesaApp.resetChallengeProgressUI();
    }
    this.clearSignedInUI();
  }

  applySignedInUser(user) {
    this.user = user;
    const nickname = (user.nickname || 'Teman').slice(0, 25);

    const nameInput = document.getElementById('input-user-name');
    if (nameInput) nameInput.value = nickname;

    localStorage.setItem('nesamate_user_name', nickname);
    if (window.nesaApp) {
      window.nesaApp.userName = nickname;
      if (typeof window.nesaApp.syncChallengeProgressFromServer === 'function') {
        window.nesaApp.syncChallengeProgressFromServer();
      }
    }

    const authCard = document.getElementById('auth-box-wrapper');
    const pill = document.getElementById('auth-user-pill');
    const nameEl = document.getElementById('auth-user-name');
    const emailEl = document.getElementById('auth-user-email');
    const startBtn = document.getElementById('btn-start');

    if (nameEl) nameEl.textContent = `Halo, ${nickname}!`;
    if (emailEl) emailEl.textContent = user.email || '';
    if (authCard) authCard.style.display = 'none';
    if (pill) pill.classList.add('is-visible');
    if (startBtn) startBtn.style.display = 'flex';
    this.clearStatus();
  }

  clearSignedInUI() {
    const authCard = document.getElementById('auth-box-wrapper');
    const pill = document.getElementById('auth-user-pill');
    const startBtn = document.getElementById('btn-start');

    if (authCard) authCard.style.display = 'block';
    if (pill) pill.classList.remove('is-visible');
    if (startBtn) startBtn.style.display = 'none';
  }

  async ensureVisitor(displayName) {
    if (this.visitorId) return this.visitorId;
    try {
      const res = await fetch(`${this.apiBase}/visitors`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ display_name: (displayName || 'Pengunjung').slice(0, 60) })
      });
      if (!res.ok) return null;
      const data = await res.json();
      if (data && data.visitor_id) {
        this.visitorId = data.visitor_id;
        localStorage.setItem('nesamate_visitor_id', String(this.visitorId));
        return this.visitorId;
      }
    } catch (err) {
      console.warn('[NesaMate Auth] Gagal mendaftarkan visitor_id:', err);
    }
    return null;
  }
}

window.nesaAuth = new NesaAuthManager();
document.addEventListener('DOMContentLoaded', () => {
  window.nesaAuth.init();
});
