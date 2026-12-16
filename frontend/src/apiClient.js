/**
 * apiClient.js
 *
 * API client for Smart Scheduler.
 *
 * TRANSPORT:
 * All calls POST to /api/proxy with `Authorization: Bearer <accessToken>` and
 * a JSON body { action, data }. The browser preflights this (non-simple
 * request); the no-auth `OPTIONS /{proxy+}` route on the HTTP API answers the
 * preflight with 2xx + CORS headers. The backend validates the Cognito
 * *access* token via cognito-idp:GetUser (no IAM needed) and dispatches on the
 * `action` field. Call `apiProxy(action, data)` directly; the action strings
 * are listed in backend/api/src/handlers/api/dispatcher.py.
 *
 * (Historical note: calls previously tunnelled through GET /health with the
 * token + payload in the query string to dodge the preflight entirely. That
 * workaround has been fully removed now that the OPTIONS route handles the
 * preflight.)
 */

import { fetchAuthSession } from 'aws-amplify/auth';
const API_BASE = import.meta.env.VITE_API_URL || 'http://localhost:8000';

/** Returns the Cognito access token. Pass forceRefresh=true to force a new token. */
async function getAccessToken(forceRefresh = false) {
    try {
        const session = await fetchAuthSession({ forceRefresh });
        return session.tokens?.accessToken?.toString() ?? '';
    } catch (e) {
        console.error('[apiClient] Could not retrieve access token:', e);
        return '';
    }
}

/**
 * Core proxy call.
 * POST /api/proxy  with  Authorization: Bearer <accessToken>  and JSON body
 * { action, data }.
 *
 * The token rides in the Authorization header (off the URL, out of access
 * logs) and the payload in the body (no URL-length limit). The preflight this
 * triggers is answered by the no-auth `OPTIONS /{proxy+}` route; the backend
 * validates the access token itself via cognito-idp:GetUser.
 *
 * On a 401, automatically retries once with a force-refreshed token in case
 * the access token had just expired.
 */
export async function apiProxy(action, data = null, _isRetry = false) {
    const token = await getAccessToken(_isRetry);
    if (!token) throw new Error('Not authenticated');

    const res = await fetch(`${API_BASE}/api/proxy`, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ action, data }),
    });
    if (!res.ok) {
        // If 401 and we haven't retried yet, force-refresh the token and try once more
        if (res.status === 401 && !_isRetry) {
            console.warn('[apiClient] Got 401, refreshing token and retrying…');
            return apiProxy(action, data, true);
        }
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || `HTTP ${res.status} at action=${action}`);
    }
    // /api/proxy always returns HTTP 200 (to avoid CORS-blocked 5xx).
    // Check the body's status field to detect backend errors.
    const body = await res.json();
    if (body?.status === 'error') {
        throw new Error(body.message || `Server error at action=${action}`);
    }
    return body;
}

/* ── Public API ─────────────────────────────────────────────────────────── */

/** Score a manually selected time slot for fairness (no side effects). */
export async function apiScoreSlot(startIso, durationMinutes, participantIds = []) {
    return apiProxy('score_slot', { startIso, durationMinutes, participantIds });
}

/** Parse a free-text meeting request into prefill fields. */
export async function apiParseMeetingNL(text) {
    return apiProxy('parse_meeting_nl', { text });
}

/** Demo mode — two mock colleagues with synthetic calendars. */
export async function apiDemoStatus() {
    return apiProxy('demo_status');
}

/** Turn demo mode on (provisions the mock colleagues) or off (hides them). */
export async function apiSetDemoMode(enabled) {
    return apiProxy(enabled ? 'demo_enable' : 'demo_disable');
}

/** Register (or renew) a Google Calendar push-notification watch channel. */
export async function apiRegisterCalendarWatch() {
    return apiProxy('register_calendar_watch');
}

/**
 * Returns { changeToken } — an opaque string that increments each time Google
 * fires a webhook notification. The frontend compares this against its cached
 * value to decide whether to re-fetch calendar events.
 */
export async function apiCheckCalendarSync() {
    return apiProxy('check_calendar_sync');
}
