export function currentCoordinates(geo = globalThis.navigator?.geolocation) {
  return new Promise((resolve, reject) => {
    if (!geo) { reject(new Error('Location is unavailable in this browser. Enter coordinates in Manage addresses.')); return }
    geo.getCurrentPosition(position => {
      const { latitude, longitude } = position.coords
      if (!Number.isFinite(latitude) || !Number.isFinite(longitude) || Math.abs(latitude) > 90 || Math.abs(longitude) > 180) {
        reject(new Error('The browser returned an invalid location. Please try again.')); return
      }
      resolve({ lat: Number(latitude.toFixed(6)), lng: Number(longitude.toFixed(6)) })
    }, error => reject(new Error(error.code === 1
      ? 'Location permission was denied. Allow location access or enter coordinates in Manage addresses.'
      : 'Could not get your location. Please try again or enter coordinates in Manage addresses.')),
    { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 })
  })
}

export const hasCoordinates = address => address?.lat != null && address?.lng != null
