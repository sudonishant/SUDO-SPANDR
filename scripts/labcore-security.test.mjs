import test from 'node:test';
import assert from 'node:assert/strict';
import {
  isPrivateIp,
  isSafeUrlTarget,
  urlAnalyze,
  extractFromEml,
  handleToolbox,
} from '../api/_lib/labcore.js';
import detonateHandler from '../api/v1/sandbox/detonate.js';

test('isPrivateIp blocks RFC1918, loopback, CGNAT, link-local, and IPv4-mapped IPv6', () => {
  for (const ip of [
    '127.0.0.1',
    '10.0.0.1',
    '172.16.5.4',
    '192.168.1.1',
    '169.254.169.254',
    '100.64.0.1',
    '0.0.0.0',
    '::1',
    'fe80::1',
    'fc00::1',
    '::ffff:127.0.0.1',
    '::ffff:7f00:1',
    '::ffff:169.254.169.254',
  ]) {
    assert.equal(isPrivateIp(ip), true, `expected ${ip} to be private/blocked`);
  }
  assert.equal(isPrivateIp('93.184.216.34'), false);
});

test('isSafeUrlTarget and urlAnalyze block SSRF on hop 0', async () => {
  for (const url of [
    'http://127.0.0.1:8080/admin',
    'http://169.254.169.254/latest/meta-data/',
    'http://[::ffff:127.0.0.1]/',
    'http://localhost:3000/',
    'http://100.64.0.1/',
  ]) {
    const guard = await isSafeUrlTarget(url);
    assert.equal(guard.safe, false, `expected ${url} to be blocked`);
    const report = await urlAnalyze(url);
    assert.equal(report.blocked, true, `expected urlAnalyze to block ${url}`);
  }
});

test('extractFromEml handles malformed EML in linear time without ReDoS', () => {
  const malformed =
    'Content-Disposition: attachment; filename="test.bin"\n' +
    'Content-Transfer-Encoding: base64\n\n' +
    'A'.repeat(100_000);
  const start = Date.now();
  const parsed = extractFromEml(malformed);
  const elapsed = Date.now() - start;
  assert.ok(elapsed < 500, `extractFromEml took too long: ${elapsed}ms`);
  assert.equal(parsed.attachments.length, 1);
  assert.equal(parsed.attachments[0].filename, 'test.bin');
});

test('CORS does not emit wildcard Access-Control-Allow-Origin', async () => {
  const makeRes = () => {
    const headers = {};
    let statusCode = 200;
    let body = null;
    return {
      headers,
      setHeader: (k, v) => { headers[k] = v; },
      status: (c) => {
        statusCode = c;
        return {
          json: (b) => { body = b; return { statusCode, body, headers }; },
          end: () => ({ statusCode, headers }),
        };
      },
    };
  };

  const res1 = makeRes();
  await handleToolbox({ method: 'GET', headers: { origin: 'https://evil.example' } }, res1);
  assert.equal(res1.headers['Access-Control-Allow-Origin'], undefined);

  const res2 = makeRes();
  await handleToolbox({ method: 'GET', headers: { origin: 'http://localhost:5173' } }, res2);
  assert.equal(res2.headers['Access-Control-Allow-Origin'], 'http://localhost:5173');

  const res3 = makeRes();
  await detonateHandler({ method: 'OPTIONS', headers: { origin: 'https://evil.example' } }, res3);
  assert.equal(res3.headers['Access-Control-Allow-Origin'], undefined);
});
