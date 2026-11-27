# RepoMap — AI-Powered Codebase Intelligence Platform

RepoMap is an architectural visualization and exploration platform designed to ingest repositories, detect file and dependency topologies, compute complexity and circular metrics, and provide interactive interactive graphs with AI analysis.

---

## Milestone 1: Authentication Core

### Features Implemented
1. **Argon2id Password Hashing & Legacy Bcrypt Migration:**
   - All newly registered accounts and updated passwords use **Argon2id** (`argon2-cffi`), following modern OWASP password storage recommendations.
   - Preserves complete backwards compatibility with existing **bcrypt** hashes. On successful authentication with a legacy bcrypt hash, the backend automatically and transparently upgrades the stored hash to Argon2id in the database with zero user interruption.
2. **Persistent JWT Revocation (`revoked_tokens` table):**
   - Every issued JWT contains a unique `jti` (JWT ID) claim.
   - On logout (`POST /api/v1/auth/logout`), the token's `jti` and expiration timestamp are saved to the persistent `revoked_tokens` database table.
   - Authenticated route checks verify that incoming tokens are not in the revocation registry before granting access.
   - Safe expired-token cleanup: Expired revocation records are automatically purged at application startup and via `cleanup_expired_revoked_tokens()`, preventing unbounded table growth without blocking connection pools.
   - Legacy tokens without `jti` remain accepted until expiration and are documented as lacking per-token revocation.
3. **Brute-Force & Rate Limiting:**
   - Both `/api/v1/auth/register` and `/api/v1/auth/login` are protected with rate limiting (`5/minute` per client IP via SlowAPI).
   - `/api/v1/auth/logout` is rate limited to `10/minute`.
4. **Security Hardening:**
   - Generic login failure responses (HTTP 401 with `"Invalid credentials."`) prevent user enumeration attacks.
   - Registration with an already existing email safely returns HTTP 409 Conflict with `"Email already in use."`.
   - No plaintext passwords or API keys are ever stored or logged.
5. **Frontend User Experience:**
   - Password visibility toggle (eye/eye-off) on authentication forms.
   - Clean loading and error status feedback.
   - Fully connected logout workflow in `Navbar.tsx` and centralized `ApiService` in `frontend/src/lib/api.ts`.

---

## Getting Started

### Backend Setup
1. Install Python dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Run automated test suite:
   ```bash
   pytest -q
   ```
3. Start the FastAPI server:
   ```bash
   uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
   ```

### Frontend Setup
1. Install Node dependencies:
   ```bash
   cd frontend
   npm install
   ```
2. Run development server:
   ```bash
   npm run dev
   ```
3. Build for production:
   ```bash
   npm run build
   ```
