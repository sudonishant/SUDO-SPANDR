import test from 'node:test';
import assert from 'node:assert/strict';
import { scoreStatus } from '../src/lib/scorePresentation.js';
import { nlpScore, combineOverall } from '../src/lib/nlp.js';
import { assessTextSignals } from '../src/lib/forensics.js';
import { urlAnalyze } from '../api/_lib/labcore.js';

test('score status follows shared review/high thresholds at boundary values', () => {
  const thresholds = { review: 35, high: 70 };
  assert.equal(scoreStatus(34, thresholds), 'NO HIGH-RISK SIGNALS OBSERVED');
  assert.equal(scoreStatus(35, thresholds), 'REVIEW');
  assert.equal(scoreStatus(69, thresholds), 'REVIEW');
  assert.equal(scoreStatus(70, thresholds), 'HIGH RISK');
});

test('combined browser score remains bounded and has a defined verdict', () => {
  const ai = nlpScore({
    subject: 'Urgent account verification',
    body: 'Verify your account immediately using the security code at https://login.example.test.',
    urls: [],
    attachments: [],
  });
  assert.ok(Number.isInteger(ai.combined));
  assert.ok(ai.combined >= 0 && ai.combined <= 100);
  assert.ok(['HIGH RISK', 'REVIEW', 'NO HIGH-RISK SIGNALS OBSERVED'].includes(ai.verdict));
  assert.equal(combineOverall(80, { combined: 80 }), 80);
  assert.equal(combineOverall(0, { combined: 80 }), 40);
});

test('untrusted receiver-auth headers and category labels never reduce the browser score', () => {
  const evidence = {
    subject: 'Urgent account notice',
    body: 'Verify your account immediately and confirm your password.',
    sender: 'person@example.test',
    urls: [],
    attachments: [],
    headerFindings: [],
    categoryId: 'otp_security',
  };
  const plain = assessTextSignals(evidence);
  const spoofed = assessTextSignals({
    ...evidence,
    headers: {
      'authentication-results': 'mx; spf=pass dkim=pass dmarc=pass arc=pass',
      'return-path': 'person@example.test',
    },
  });
  assert.equal(spoofed.risk_score, plain.risk_score);
  assert.equal(spoofed.score_breakdown.deductions.length, 0);
});

test('ledger formula distinguishes a raw score from its clamped final score', () => {
  const result = assessTextSignals({
    subject: 'Urgent password reset',
    body: 'Verify your account immediately.',
    urls: [],
    attachments: [],
    headerFindings: [{ id: 'test', label: 'synthetic positive test weight', weight: 200 }],
  });
  assert.ok(result.score_breakdown.raw_score > 100);
  assert.equal(result.risk_score, 100);
  assert.match(result.score_breakdown.formula, /raw score; clamped to 0–100 = 100 final/);
});

test('serverless URL analysis does not make outbound requests, including loopback targets', async () => {
  const originalFetch = globalThis.fetch;
  let called = false;
  globalThis.fetch = async () => { called = true; throw new Error('fetch must not run'); };
  try {
    const result = await urlAnalyze('http://127.0.0.1:8000/admin');
    assert.equal(called, false);
    assert.equal(result.live_fetch_available, false);
    assert.equal(result.page.status, 'not_fetched');
    assert.match(result.disclaimer, /No DNS lookup, HTTP fetch/i);
  } finally {
    globalThis.fetch = originalFetch;
  }
});
