export function canPlaceOrder(quote, confirmed, highConfirmed, placing = false, now = Date.now()) {
  return Boolean(quote?.confirmation_id && confirmed && !placing &&
    (!quote.requires_high_value_confirmation || highConfirmed) &&
    Number.isFinite(Date.parse(quote.expires_at)) && Date.parse(quote.expires_at) > now)
}
