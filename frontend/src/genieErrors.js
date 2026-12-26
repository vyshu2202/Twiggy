export function genieErrorMessage(error) {
  const message = error?.message
  if (message && !['Something went wrong. Please try again.'].includes(message)) {
    return message
  }
  return {
    429: 'The AI service is receiving too many requests. Please try again later.',
    503: 'The AI service is temporarily unavailable. Please try again shortly.',
    504: 'The AI assistant took too long to respond. Please try again.',
  }[error?.status] || 'The AI service could not be reached. Please try again shortly.'
}
