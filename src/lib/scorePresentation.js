/** Score labels shared by the scorer panels; thresholds come from scoring_rules.json. */
export function scoreStatus(score, thresholds = { review: 35, high: 70 }) {
  const value = Number(score) || 0;
  if (value >= thresholds.high) return 'HIGH RISK';
  if (value >= thresholds.review) return 'REVIEW';
  return 'NO HIGH-RISK SIGNALS OBSERVED';
}
