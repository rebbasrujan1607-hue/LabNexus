import test from 'node:test'
import assert from 'node:assert/strict'
import { commonFaultQuery, commonFaultDraft } from './commonFaults.js'

test('common fault filters are encoded and scoped to the selected lab', () => {
  const query = commonFaultQuery({ page: 2, search: ' MySQL & service ', category: 'database', lab: '7', scope: 'sample' })
  assert.equal(query.get('page'), '2')
  assert.equal(query.get('search'), 'MySQL & service')
  assert.equal(query.get('category'), 'database')
  assert.equal(query.get('lab_id'), '7')
  assert.equal(query.get('record_scope'), 'sample')
})

test('empty filters are omitted', () => {
  assert.equal(commonFaultQuery({ search: '  ' }).toString(), 'page=1&limit=30')
})

test('assistant draft uses the taxonomy label and asks for safe checks', () => {
  assert.equal(commonFaultDraft('MySQL service issue'),
    'Help me investigate this reported condition: MySQL service issue. What safe checks can I perform?')
})
