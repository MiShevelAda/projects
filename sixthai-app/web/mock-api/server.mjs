// Mock of the SixthAI API contract (docs/API.md). In-memory, one process, no dependencies.
// Not for production. Passwords are kept in plain text on purpose: this is a dev tool.
import http from 'node:http';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  buildMoments,
  buildTimeline,
  buildTranscript,
  CAVEATS,
  DURATION_S,
  NEXT_QUESTIONS,
  POINT_TO_CHECK,
  SUMMARY,
  TOPICS,
} from './fixture.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const CLIP = fs.readFileSync(path.join(here, 'fixtures', 'clip.mp4'));

const PORT = Number(process.env.MOCK_PORT || 4010);
const FAST = process.env.MOCK_FAST === '1';
const EVAL_MODE = (process.env.EVAL_MODE ?? 'true') !== 'false';
const STEP_MS = FAST ? 120 : 1500;
const MAX_CHUNK = 8 * 1024 * 1024;
const MAX_UPLOAD = Number(process.env.MAX_UPLOAD_MB || 2048) * 1024 * 1024;
const EXT = ['mp4', 'mov', 'webm', 'mkv', 'm4a', 'mp3', 'wav'];
const STEPS = ['transcribing', 'labelling_speakers', 'reading_voice', 'reading_face', 'finding_moments', 'writing_debrief', 'cutting_clips'];
const PAUSE_AFTER = 'labelling_speakers';

const ADMIN = { email: process.env.ADMIN_EMAIL || 'admin@example.com', password: process.env.ADMIN_PASSWORD || 'admin-password-1' };
// Magic fixture values (mirror backend errors, see docs/API.md "Backend deviations"):
//   chunk upload, by file name:  "quota" 413 quota_exceeded, "toolong" 413 media_too_long,
//                                "hires" 413 resolution_too_large, "notmedia" 415 unsupported_media
//   call title tokens:           [busy-process] first process 429 too_many_jobs,
//                                [busy-counterpart] first counterpart 429 too_many_jobs,
//                                [slow-delete] delete takes 1.2 s, [hang-delete] delete takes 4 s
//   signup:                      a taken email gives the generic 400 signup_failed
const DELETE_SLOW_MS = Number(process.env.MOCK_DELETE_SLOW_MS || 1200);
const DELETE_HANG_MS = Number(process.env.MOCK_DELETE_HANG_MS || 4000);
export const SEED_INVITE = process.env.MOCK_INVITE || 'BETA-DEMO';

const rid = (n = 12) => crypto.randomBytes(n).toString('hex');
const db = {
  users: new Map(), // id -> {id,email,password,role,settings}
  sessions: new Map(), // token -> {uid, v}; v must equal the user's tokenVersion
  invites: new Map(), // code -> {code,max_uses,uses,expires_at}
  calls: new Map(),
  feedback: new Map(), // `${userId}:${momentId}` -> {rating, comment}
  callFeedback: [],
};
let userSeq = 1;

function addUser(email, password, role = 'user') {
  const u = { id: userSeq++, email: email.toLowerCase(), password, role, tokenVersion: 1, settings: { retention_days: 30, language: 'en' } };
  db.users.set(u.id, u);
  return u;
}
addUser(ADMIN.email, ADMIN.password, 'admin');
db.invites.set(SEED_INVITE, { code: SEED_INVITE, max_uses: 1000, uses: 0, expires_at: null });

// ---------- helpers

function parseCookies(req) {
  const out = {};
  for (const part of (req.headers.cookie || '').split(';')) {
    const i = part.indexOf('=');
    if (i > 0) out[part.slice(0, i).trim()] = decodeURIComponent(part.slice(i + 1).trim());
  }
  return out;
}

function send(res, status, body, extra = {}) {
  const headers = { ...extra };
  if (body === undefined) {
    res.writeHead(status, headers);
    res.end();
    return;
  }
  headers['Content-Type'] = 'application/json';
  res.writeHead(status, headers);
  res.end(JSON.stringify(body));
}

const bad = (res, status, detail) => send(res, status, { detail });

function readBody(req, limit = MAX_CHUNK + 1024) {
  return new Promise((resolve, reject) => {
    const parts = [];
    let size = 0;
    req.on('data', (c) => {
      size += c.length;
      if (size > limit) {
        reject(Object.assign(new Error('too_large'), { status: 413 }));
        req.destroy();
        return;
      }
      parts.push(c);
    });
    req.on('end', () => resolve(Buffer.concat(parts)));
    req.on('error', reject);
  });
}

async function readJson(req) {
  const buf = await readBody(req, 1024 * 1024);
  if (!buf.length) return {};
  try {
    return JSON.parse(buf.toString('utf8'));
  } catch {
    return null;
  }
}

function hash(str) {
  let h = 2166136261;
  for (let i = 0; i < str.length; i++) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

function shuffled(arr, seed) {
  const a = [...arr];
  let s = seed || 1;
  for (let i = a.length - 1; i > 0; i--) {
    s = (Math.imul(s, 1664525) + 1013904223) >>> 0;
    const j = s % (i + 1);
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

// ---------- calls

function newCall(user, body) {
  const id = `c${rid(5)}`;
  const mdefs = buildMoments();
  const list = EVAL_MODE ? mdefs : mdefs.filter((m) => m.flagged);
  const ordered = EVAL_MODE ? shuffled(list, hash(id)) : list;
  const call = {
    id,
    userId: user.id,
    title: String(body.title || 'Untitled call').slice(0, 120),
    language: body.language || 'auto',
    created_at: new Date().toISOString(),
    consent: { ...body.consent, at: new Date().toISOString() },
    status: 'created',
    stepIdx: -1,
    paused: false,
    counterpart: null,
    chunks: new Map(),
    totalChunks: null,
    filename: null,
    bytes: 0,
    timer: null,
    moments: ordered.map((d, i) => ({ ...d, id: `${id}-m${i + 1}` })),
  };
  db.calls.set(id, call);
  return call;
}

function ownCall(req, res, user, id) {
  const call = db.calls.get(id);
  if (!call || call.userId !== user.id) {
    bad(res, 404, 'not_found');
    return null;
  }
  return call;
}

function scheduleJob(call) {
  clearTimeout(call.timer);
  const tick = () => {
    if (!db.calls.has(call.id)) return;
    if (call.stepIdx >= 0 && STEPS[call.stepIdx] === PAUSE_AFTER && !call.counterpart) {
      call.status = 'awaiting_counterpart';
      return;
    }
    call.stepIdx += 1;
    if (call.stepIdx >= STEPS.length) {
      call.status = 'done';
      return;
    }
    call.status = 'processing';
    call.timer = setTimeout(tick, STEP_MS);
  };
  call.status = call.stepIdx < 0 ? 'queued' : 'processing';
  call.timer = setTimeout(tick, STEP_MS);
}

function callDetail(call) {
  const awaiting = call.status === 'awaiting_counterpart' || call.status === 'done';
  const progress =
    call.status === 'done'
      ? 1
      : call.stepIdx < 0
        ? 0
        : call.status === 'awaiting_counterpart'
          ? (call.stepIdx + 1) / STEPS.length
          : (call.stepIdx + 0.5) / STEPS.length;
  const d = {
    id: call.id,
    title: call.title,
    status: call.status,
    step: call.status === 'processing' ? STEPS[call.stepIdx] : call.status === 'awaiting_counterpart' ? PAUSE_AFTER : null,
    progress,
    eta_s: call.status === 'processing' ? Math.round(((STEPS.length - call.stepIdx) * STEP_MS) / 1000) : null,
    error: null,
    source_type: call.filename && /\.(m4a|mp3|wav)$/i.test(call.filename) ? 'audio' : 'video',
    duration_s: call.status === 'done' || awaiting ? DURATION_S : null,
    language: call.language === 'auto' ? 'en' : call.language,
    counterpart: call.counterpart,
  };
  if (awaiting) {
    const tr = buildTranscript();
    d.speakers = ['S1', 'S2'].map((label) => {
      const own = tr.filter((l) => l.speaker === label);
      return { label, sample_quotes: own.slice(0, 2).map((l) => l.text), utterance_count: own.length };
    });
  }
  return d;
}

const revealed = (call, userId) =>
  !EVAL_MODE || call.moments.every((m) => db.feedback.has(`${userId}:${m.id}`));

function debrief(call, user) {
  const rev = revealed(call, user.id);
  const moments = call.moments.map((m) => {
    const fb = db.feedback.get(`${user.id}:${m.id}`);
    const base = {
      id: m.id,
      start_s: m.start_s,
      end_s: m.end_s,
      quote: m.quote,
      before: m.before,
      after: m.after,
      clip_url: m.hasClip ? `/api/clips/${m.id}` : null,
      rating: fb?.rating ?? null,
    };
    if (rev && m.flagged && m.detail) Object.assign(base, m.detail);
    return base;
  });
  const out = {
    title: call.title,
    duration_s: DURATION_S,
    source_type: 'video',
    quality: { video: 'limited', notes: ['Low light in the first three minutes.'] },
    eval_mode: EVAL_MODE,
    revealed: rev,
    summary: SUMMARY,
    point_to_check: POINT_TO_CHECK,
    next_questions: NEXT_QUESTIONS,
    caveats: CAVEATS,
    topics: TOPICS,
    moments,
  };
  return out;
}

// ---------- routing

const routes = [];
const route = (method, pattern, handler, opts = {}) => {
  const keys = [];
  const re = new RegExp(
    '^' + pattern.replace(/:(\w+)/g, (_, k) => (keys.push(k), '([^/]+)')) + '$',
  );
  routes.push({ method, re, keys, handler, auth: opts.auth !== false, admin: !!opts.admin });
};

route('POST', '/api/auth/signup', async (ctx) => {
  const b = ctx.body;
  if (!b || typeof b.email !== 'string' || typeof b.password !== 'string') return bad(ctx.res, 422, 'invalid');
  const inv = db.invites.get(String(b.invite_code || ''));
  const expired = inv?.expires_at && Date.parse(inv.expires_at) < Date.now();
  if (!inv || inv.uses >= inv.max_uses || expired) return bad(ctx.res, 400, 'invite_invalid');
  if (b.password.length < 10) return bad(ctx.res, 422, 'password_too_short');
  // Same answer for every refusal after the invite check, so the response never says whether the email exists.
  if ([...db.users.values()].some((u) => u.email === b.email.toLowerCase())) return bad(ctx.res, 400, 'signup_failed');
  inv.uses += 1;
  const u = addUser(b.email, b.password);
  startSession(ctx, u);
  send(ctx.res, 201, { id: u.id, email: u.email, role: u.role }, ctx.setCookies());
}, { auth: false });

route('POST', '/api/auth/login', async (ctx) => {
  const b = ctx.body || {};
  const u = [...db.users.values()].find((x) => x.email === String(b.email || '').toLowerCase());
  if (!u || u.password !== b.password) return bad(ctx.res, 401, 'invalid_credentials');
  startSession(ctx, u);
  send(ctx.res, 200, { id: u.id, email: u.email, role: u.role }, ctx.setCookies());
}, { auth: false });

route('POST', '/api/auth/logout', async (ctx) => {
  // Logout ends every session of the user, on every device.
  if (ctx.user) ctx.user.tokenVersion += 1;
  if (ctx.cookies.session) db.sessions.delete(ctx.cookies.session);
  ctx.cookieOut.push('session=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax');
  send(ctx.res, 204, undefined, ctx.setCookies());
}, { auth: false });

route('GET', '/api/auth/me', async (ctx) => {
  if (!ctx.user) return send(ctx.res, 401, { detail: 'not_authenticated' }, ctx.setCookies());
  send(ctx.res, 200, { id: ctx.user.id, email: ctx.user.email, role: ctx.user.role }, ctx.setCookies());
}, { auth: false });

route('POST', '/api/auth/password', async (ctx) => {
  const b = ctx.body || {};
  if (typeof b.current_password !== 'string' || typeof b.new_password !== 'string') return bad(ctx.res, 422, 'invalid');
  if (ctx.user.password !== b.current_password) return bad(ctx.res, 401, 'invalid_credentials');
  if (b.new_password.length < 10) return bad(ctx.res, 422, 'password_too_short');
  ctx.user.password = b.new_password;
  // Ends every session, then gives the calling browser a fresh one.
  ctx.user.tokenVersion += 1;
  if (ctx.cookies.session) db.sessions.delete(ctx.cookies.session);
  startSession(ctx, ctx.user);
  send(ctx.res, 204, undefined, ctx.setCookies());
});

function startSession(ctx, u) {
  const token = rid(16);
  db.sessions.set(token, { uid: u.id, v: u.tokenVersion });
  ctx.cookieOut.push(`session=${token}; Path=/; HttpOnly; SameSite=Lax`);
  const csrf = rid(12);
  ctx.csrf = csrf;
  ctx.cookieOut.push(`csrf=${csrf}; Path=/; SameSite=Lax`);
}

route('POST', '/api/calls', async (ctx) => {
  const b = ctx.body || {};
  const c = b.consent || {};
  if (c.informed !== true || c.external_party !== true || c.terms !== true) return bad(ctx.res, 422, 'consent_required');
  const today = new Date().toISOString().slice(0, 10);
  const n = [...db.calls.values()].filter((x) => x.userId === ctx.user.id && x.created_at.slice(0, 10) === today).length;
  if (n >= 10) return bad(ctx.res, 429, 'daily_limit');
  const call = newCall(ctx.user, b);
  send(ctx.res, 201, { id: call.id, status: 'created' });
});

route('PUT', '/api/calls/:id/chunks/:n', async (ctx) => {
  const call = ownCall(ctx.req, ctx.res, ctx.user, ctx.params.id);
  if (!call) return;
  const n = Number(ctx.params.n);
  const total = Number(ctx.req.headers['x-total-chunks']);
  const filename = String(ctx.req.headers['x-filename'] || '');
  const ext = filename.split('.').pop()?.toLowerCase();
  if (!Number.isInteger(n) || n < 0 || !Number.isInteger(total) || total < 1 || n >= total) return bad(ctx.res, 422, 'bad_chunk');
  if (!EXT.includes(ext)) return bad(ctx.res, 422, 'unsupported_type');
  const lower = filename.toLowerCase();
  const reset = (status, detail) => {
    call.chunks.clear();
    call.status = 'created';
    return bad(ctx.res, status, detail);
  };
  if (lower.includes('quota')) return reset(413, 'quota_exceeded');
  if (lower.includes('toolong')) return reset(413, 'media_too_long');
  if (lower.includes('hires')) return reset(413, 'resolution_too_large');
  if (lower.includes('notmedia')) return reset(415, 'unsupported_media');
  let buf;
  try {
    buf = await readBody(ctx.req);
  } catch (e) {
    return bad(ctx.res, e.status || 400, 'chunk_too_large');
  }
  if (buf.length > MAX_CHUNK) return bad(ctx.res, 413, 'chunk_too_large');
  // Failure injection for the retry test: MOCK_FAIL_CHUNK_ONCE=<n> fails that chunk once.
  if (process.env.MOCK_FAIL_CHUNK_ONCE && Number(process.env.MOCK_FAIL_CHUNK_ONCE) === n && !call.failedOnce) {
    call.failedOnce = true;
    return bad(ctx.res, 503, 'try_again');
  }
  call.totalChunks = total;
  call.filename = filename;
  call.chunks.set(n, buf.length);
  call.bytes = [...call.chunks.values()].reduce((a, b) => a + b, 0);
  if (call.bytes > MAX_UPLOAD) return bad(ctx.res, 413, 'too_large');
  call.status = 'uploading';
  send(ctx.res, 200, { received: n });
});

route('POST', '/api/calls/:id/process', async (ctx) => {
  const call = ownCall(ctx.req, ctx.res, ctx.user, ctx.params.id);
  if (!call) return;
  if (!call.totalChunks || call.chunks.size < call.totalChunks) return bad(ctx.res, 409, 'chunks_missing');
  if (call.status === 'queued' || call.status === 'processing') return send(ctx.res, 202, {});
  if (call.title.includes('[busy-process]') && !call.busyProcessOnce) {
    call.busyProcessOnce = true;
    return bad(ctx.res, 429, 'too_many_jobs');
  }
  const c = call.consent;
  if (!(c.informed && c.external_party && c.terms)) return bad(ctx.res, 422, 'consent_required');
  const running = [...db.calls.values()].filter((x) => x.userId === ctx.user.id && ['queued', 'processing'].includes(x.status)).length;
  if (running >= 2) return bad(ctx.res, 429, 'too_many_jobs');
  scheduleJob(call);
  send(ctx.res, 202, {});
});

route('GET', '/api/calls', async (ctx) => {
  const rows = [...db.calls.values()]
    .filter((c) => c.userId === ctx.user.id)
    .sort((a, b) => b.created_at.localeCompare(a.created_at))
    .map((c) => ({
      id: c.id,
      title: c.title,
      created_at: c.created_at,
      duration_s: c.status === 'done' ? DURATION_S : null,
      status: c.status,
      source_type: c.filename ? (/\.(m4a|mp3|wav)$/i.test(c.filename) ? 'audio' : 'video') : null,
      moment_count: c.status === 'done' ? c.moments.filter((m) => m.flagged).length : null,
    }));
  send(ctx.res, 200, rows);
});

route('GET', '/api/calls/:id', async (ctx) => {
  const call = ownCall(ctx.req, ctx.res, ctx.user, ctx.params.id);
  if (call) send(ctx.res, 200, callDetail(call));
});

route('POST', '/api/calls/:id/counterpart', async (ctx) => {
  const call = ownCall(ctx.req, ctx.res, ctx.user, ctx.params.id);
  if (!call) return;
  if (call.status !== 'awaiting_counterpart') return bad(ctx.res, 409, 'wrong_status');
  if (!['S1', 'S2'].includes(ctx.body?.speaker)) return bad(ctx.res, 422, 'bad_speaker');
  if (call.title.includes('[busy-counterpart]') && !call.busyCounterpartOnce) {
    call.busyCounterpartOnce = true;
    return bad(ctx.res, 429, 'too_many_jobs');
  }
  call.counterpart = ctx.body.speaker;
  call.stepIdx = STEPS.indexOf(PAUSE_AFTER);
  scheduleJob(call);
  send(ctx.res, 202, {});
});

route('DELETE', '/api/calls/:id', async (ctx) => {
  const call = ownCall(ctx.req, ctx.res, ctx.user, ctx.params.id);
  if (!call) return;
  // The real backend waits up to 15 s for a running job to stop before it deletes.
  const wait = call.title.includes('[hang-delete]') ? DELETE_HANG_MS : call.title.includes('[slow-delete]') ? DELETE_SLOW_MS : 0;
  if (wait) await new Promise((r) => setTimeout(r, wait));
  clearTimeout(call.timer);
  db.calls.delete(call.id);
  if (!ctx.res.writableEnded && !ctx.res.destroyed) send(ctx.res, 204);
});

function needDone(ctx) {
  const call = ownCall(ctx.req, ctx.res, ctx.user, ctx.params.id);
  if (!call) return null;
  if (call.status !== 'done') {
    bad(ctx.res, 409, 'not_done');
    return null;
  }
  return call;
}

route('GET', '/api/calls/:id/debrief', async (ctx) => {
  const call = needDone(ctx);
  if (call) send(ctx.res, 200, debrief(call, ctx.user));
});

route('GET', '/api/calls/:id/transcript', async (ctx) => {
  const call = needDone(ctx);
  if (!call) return;
  const show = revealed(call, ctx.user.id);
  const byLine = new Map(call.moments.map((m) => [m.lineIndex, m]));
  send(
    ctx.res,
    200,
    buildTranscript().map((l) => ({
      index: l.index,
      speaker: l.speaker,
      start_s: l.start_s,
      end_s: l.end_s,
      text: l.text,
      moment_id: show && byLine.has(l.index) && (byLine.get(l.index).flagged || !EVAL_MODE) ? byLine.get(l.index).id : null,
    })),
  );
});

route('GET', '/api/calls/:id/timeline', async (ctx) => {
  const call = needDone(ctx);
  if (!call) return;
  const show = revealed(call, ctx.user.id);
  const tl = buildTimeline();
  send(ctx.res, 200, {
    duration_s: tl.duration_s,
    text_sentiment: tl.text_sentiment,
    nonverbal: show ? tl.nonverbal : [],
    moments: show ? call.moments.filter((m) => m.flagged).map((m) => ({ id: m.id, t: m.start_s })) : [],
  });
});

route('GET', '/api/calls/:id/export.json', async (ctx) => {
  const call = needDone(ctx);
  if (!call) return;
  send(ctx.res, 200, debrief(call, ctx.user), {
    'Content-Disposition': `attachment; filename="debrief-${call.id}.json"`,
  });
});

route('GET', '/api/clips/:id', async (ctx) => {
  const mid = ctx.params.id;
  const call = [...db.calls.values()].find((c) => c.userId === ctx.user.id && c.moments.some((m) => m.id === mid));
  const m = call?.moments.find((x) => x.id === mid);
  if (!m || !m.hasClip) return bad(ctx.res, 404, 'not_found');
  const range = /bytes=(\d*)-(\d*)/.exec(ctx.req.headers.range || '');
  const size = CLIP.length;
  if (range) {
    const start = range[1] ? Number(range[1]) : 0;
    const end = range[2] ? Math.min(Number(range[2]), size - 1) : size - 1;
    ctx.res.writeHead(206, {
      'Content-Type': 'video/mp4',
      'Content-Range': `bytes ${start}-${end}/${size}`,
      'Accept-Ranges': 'bytes',
      'Content-Length': end - start + 1,
    });
    ctx.res.end(CLIP.subarray(start, end + 1));
    return;
  }
  ctx.res.writeHead(200, { 'Content-Type': 'video/mp4', 'Accept-Ranges': 'bytes', 'Content-Length': size });
  ctx.res.end(CLIP);
});

route('POST', '/api/feedback', async (ctx) => {
  const b = ctx.body || {};
  if (!['yes', 'no', 'unsure'].includes(b.rating)) return bad(ctx.res, 422, 'bad_rating');
  if (b.comment != null && String(b.comment).length > 500) return bad(ctx.res, 422, 'comment_too_long');
  const owns = [...db.calls.values()].some((c) => c.userId === ctx.user.id && c.moments.some((m) => m.id === b.moment_id));
  if (!owns) return bad(ctx.res, 404, 'not_found');
  // Ratings are final once the debrief is revealed in eval mode.
  const own = [...db.calls.values()].find((c) => c.userId === ctx.user.id && c.moments.some((m) => m.id === b.moment_id));
  if (EVAL_MODE && revealed(own, ctx.user.id)) return bad(ctx.res, 409, 'already_revealed');
  db.feedback.set(`${ctx.user.id}:${b.moment_id}`, { rating: b.rating, comment: b.comment ?? null });
  send(ctx.res, 200, { ok: true });
});

route('POST', '/api/feedback/call', async (ctx) => {
  const b = ctx.body || {};
  if (!Number.isInteger(b.useful) || b.useful < 1 || b.useful > 5) return bad(ctx.res, 422, 'bad_score');
  const call = db.calls.get(b.call_id);
  if (!call || call.userId !== ctx.user.id) return bad(ctx.res, 404, 'not_found');
  db.callFeedback.push({ user: ctx.user.id, call_id: b.call_id, useful: b.useful, comment: b.comment ?? null });
  send(ctx.res, 200, { ok: true });
});

route('GET', '/api/me/settings', async (ctx) => send(ctx.res, 200, ctx.user.settings));
route('PUT', '/api/me/settings', async (ctx) => {
  const b = ctx.body || {};
  if (![7, 30, 90].includes(b.retention_days) || !['en', 'de'].includes(b.language)) return bad(ctx.res, 422, 'invalid');
  ctx.user.settings = { retention_days: b.retention_days, language: b.language };
  send(ctx.res, 200, ctx.user.settings);
});
route('DELETE', '/api/me/data', async (ctx) => {
  for (const c of [...db.calls.values()]) {
    if (c.userId === ctx.user.id) {
      clearTimeout(c.timer);
      db.calls.delete(c.id);
    }
  }
  send(ctx.res, 204);
});

route('POST', '/api/admin/invites', async (ctx) => {
  const b = ctx.body || {};
  const code = `INV-${rid(3).toUpperCase()}`;
  db.invites.set(code, {
    code,
    max_uses: Number(b.max_uses) || 1,
    uses: 0,
    expires_at: new Date(Date.now() + (Number(b.expires_days) || 14) * 86400000).toISOString(),
  });
  send(ctx.res, 200, { code });
}, { admin: true });
route('GET', '/api/admin/invites', async (ctx) => send(ctx.res, 200, [...db.invites.values()]), { admin: true });

route('GET', '/api/admin/stats', async (ctx) => {
  const rate = (rows) => (rows.length ? rows.filter((r) => r.rating === 'yes').length / rows.length : null);
  const flagged = [];
  const random = [];
  const byConf = { high: [], medium: [], low: [] };
  const byCh = { face: [], voice: [], body: [] };
  for (const [key, fb] of db.feedback) {
    const mid = key.split(':')[1];
    const m = [...db.calls.values()].flatMap((c) => c.moments).find((x) => x.id === mid);
    if (!m) continue;
    if (m.flagged) {
      flagged.push(fb);
      byConf[m.detail.confidence].push(fb);
      m.detail.channels.forEach((c) => byCh[c].push(fb));
    } else random.push(fb);
  }
  const calls = [...db.calls.values()];
  const mapRate = (o) => Object.fromEntries(Object.entries(o).map(([k, v]) => [k, rate(v)]));
  const rf = rate(flagged);
  const rr = rate(random);
  send(ctx.res, 200, {
    users: db.users.size,
    calls: calls.length,
    failed_calls: calls.filter((c) => c.status === 'failed').length,
    avg_processing_s_per_media_minute: 14.2,
    feedback: {
      rated: db.feedback.size,
      useful_rate_flagged: rf,
      useful_rate_random: rr,
      by_confidence: mapRate(byConf),
      by_channel: mapRate(byCh),
      n_flagged: flagged.length,
      n_random: random.length,
      bar_met: rf == null || rr == null || flagged.length + random.length < 20 ? null : rf >= rr + 0.15,
    },
  });
}, { admin: true });
route('GET', '/api/admin/failed', async (ctx) => send(ctx.res, 200, []), { admin: true });
route('GET', '/api/admin/feedback.csv', async (ctx) => {
  const lines = ['user,moment_id,rating,comment'];
  for (const [k, v] of db.feedback) lines.push(`${k.split(':')[0]},${k.split(':')[1]},${v.rating},"${(v.comment ?? '').replace(/"/g, '""')}"`);
  ctx.res.writeHead(200, { 'Content-Type': 'text/csv', 'Content-Disposition': 'attachment; filename="feedback.csv"' });
  ctx.res.end(lines.join('\n'));
}, { admin: true });

// ---------- server

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, 'http://x');
  const cookies = parseCookies(req);
  const cookieOut = [];
  const ctx = {
    req,
    res,
    cookies,
    cookieOut,
    csrf: cookies.csrf,
    user: null,
    params: {},
    body: null,
    setCookies() {
      return cookieOut.length ? { 'Set-Cookie': cookieOut } : {};
    },
  };
  const sess = db.sessions.get(cookies.session);
  if (sess) {
    const u = db.users.get(sess.uid);
    ctx.user = u && u.tokenVersion === sess.v ? u : null;
  }
  // Every response carries a csrf cookie if the browser has none yet.
  if (!cookies.csrf) {
    ctx.csrf = rid(12);
    cookieOut.push(`csrf=${ctx.csrf}; Path=/; SameSite=Lax`);
  }
  // Wrap writeHead so cookies are attached to whatever response goes out.
  const origWriteHead = res.writeHead.bind(res);
  res.writeHead = (status, headers = {}) => {
    const h = { ...headers };
    if (cookieOut.length && !h['Set-Cookie']) h['Set-Cookie'] = cookieOut;
    return origWriteHead(status, h);
  };

  if (!url.pathname.startsWith('/api/')) return bad(res, 404, 'not_found');
  const match = routes.find((r) => r.method === req.method && r.re.test(url.pathname));
  if (!match) return bad(res, 404, 'not_found');
  const m = match.re.exec(url.pathname);
  match.keys.forEach((k, i) => (ctx.params[k] = decodeURIComponent(m[i + 1])));

  try {
    if (['POST', 'PUT', 'PATCH', 'DELETE'].includes(req.method)) {
      const header = req.headers['x-csrf-token'];
      // Login and signup run before a csrf cookie can exist on a first visit, so they are exempt here.
      const exempt = ['/api/auth/login', '/api/auth/signup'].includes(url.pathname);
      if (!exempt && (!header || header !== cookies.csrf)) return bad(res, 403, 'csrf');
    }
    if (match.auth && !ctx.user) return bad(res, 401, 'not_authenticated');
    if (match.admin && ctx.user.role !== 'admin') return bad(res, 403, 'forbidden');
    if (!(req.method === 'PUT' && /\/chunks\//.test(url.pathname))) {
      if (['POST', 'PUT', 'PATCH'].includes(req.method)) {
        ctx.body = await readJson(req);
        if (ctx.body === null) return bad(res, 400, 'bad_json');
      }
    }
    await match.handler(ctx);
  } catch (e) {
    console.error(e);
    if (!res.headersSent) bad(res, e.status || 500, 'server_error');
  }
});

server.listen(PORT, '127.0.0.1', () => {
  console.log(`mock api on http://127.0.0.1:${PORT}  invite=${SEED_INVITE}  admin=${ADMIN.email}  eval_mode=${EVAL_MODE}`);
});
