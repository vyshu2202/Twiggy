import test from 'node:test'
import assert from 'node:assert/strict'
import { currentCoordinates, hasCoordinates } from '../src/location.js'

test('location is rounded to database precision', async () => {
  const geo = { getCurrentPosition: success => success({ coords: { latitude: 17.385044123, longitude: 78.486671987 } }) }
  assert.deepEqual(await currentCoordinates(geo), { lat: 17.385044, lng: 78.486672 })
  assert.equal(hasCoordinates({ lat: 0, lng: 0 }), true)
  assert.equal(hasCoordinates({ lat: null, lng: null }), false)
})

test('location permission and invalid coordinates have helpful errors', async () => {
  await assert.rejects(currentCoordinates({ getCurrentPosition: (_, fail) => fail({ code: 1 }) }), /permission was denied/)
  await assert.rejects(currentCoordinates({ getCurrentPosition: ok => ok({ coords: { latitude: 100, longitude: 1 } }) }), /invalid location/)
})
