import test from 'node:test'
import assert from 'node:assert/strict'
import { genieErrorMessage } from '../src/genieErrors.js'

test('Genie displays classified messages and useful fallback messages', () => {
  for (const [status, expected] of [[503, /temporarily unavailable/], [504, /too long/], [429, /too many/]]) {
    assert.match(genieErrorMessage({ status, message: 'Something went wrong. Please try again.' }), expected)
  }
  assert.equal(genieErrorMessage({ status: 503, message: 'The AI assistant is not configured correctly.' }),
    'The AI assistant is not configured correctly.')
  assert.equal(genieErrorMessage({ status: 503, message: 'The AI service is temporarily unavailable. Please try again shortly.' }),
    'The AI service is temporarily unavailable. Please try again shortly.')
})
