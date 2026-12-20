import test from 'node:test'
import assert from 'node:assert/strict'
import { getComplaintComputers, getComplaintLabs, getComplaints, signInStaff, solveComplaint, submitComplaint } from './complaints.js'

test('complaint workflow sends only permitted fields and uses cookie sessions', async t => {
  const original = globalThis.fetch
  t.after(() => { globalThis.fetch = original })
  const calls = []
  globalThis.fetch = async (url, options) => {
    calls.push({ url, options })
    return new Response(JSON.stringify({ ok: true }), { status: 200 })
  }
  await getComplaintLabs()
  await getComplaintComputers(7)
  await submitComplaint({ lab_id: 7, computer_id: 9, category: 'hardware', description: 'Screen flickers' })
  await getComplaints(true, { category: 'hardware', status: 'pending' })
  await signInStaff({ username: 'staff', password: 'test-only-password' })
  await solveComplaint(3)
  assert.deepEqual(calls.map(c => c.url), ['/api/complaints/labs', '/api/complaints/labs/7/computers',
    '/api/complaints', '/api/complaints/staff?category=hardware&status=pending', '/api/staff/session', '/api/complaints/3/solve'])
  assert.ok(calls.every(c => c.options.credentials === 'same-origin'))
  assert.deepEqual(Object.keys(JSON.parse(calls[2].options.body)).sort(), ['category', 'computer_id', 'description', 'lab_id'])
})

test('duplicate response retains the exact server message', async t => {
  const original = globalThis.fetch
  t.after(() => { globalThis.fetch = original })
  globalThis.fetch = async () => new Response(JSON.stringify({ error: { code: 'duplicate_complaint', message: 'This complaint already exists.' } }), { status: 409 })
  await assert.rejects(submitComplaint({}), e => e.status === 409 && e.message === 'This complaint already exists.')
})
