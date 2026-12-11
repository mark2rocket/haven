'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const { apiPath } = require('../src/ui-bridge')

test('화면 요청을 Haven API에만 연결한다', () => {
  for (const [path, method] of [
    ['/inbox?project=fall', 'GET'],
    ['/approvals/app-1/request-changes', 'POST'],
    ['/projects/fall/exports/utm_table-ut1-v1.csv', 'GET'],
    ['/projects/fall', 'PATCH'],
    ['/settings', 'PUT']
  ]) {
    assert.equal(apiPath(path, method), '/api/plugins/haven-marketing' + path)
  }
  for (const path of [
    '//elsewhere.example',
    '/../health',
    '/%2e%2e/other',
    'https://example.org/',
    '/runs#fragment'
  ]) {
    assert.throws(() => apiPath(path, 'GET'))
  }
  assert.throws(() => apiPath('/projects/fall', 'DELETE'))
})
