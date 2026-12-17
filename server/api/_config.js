// Household-specific settings (names, currency, which bank descriptions are transfers or savings).
// config.local.json is yours and git-ignored; config.example.json is the template.
let c;
try { c = require("../config.local.json"); } catch { c = require("../config.example.json"); }
module.exports = {
  ...c,
  ownerIds: Object.keys(c.owners || {}),
  INTERNAL: new RegExp(c.internal_transfers || "$^", "i"),
  SAVINGS: new RegExp(c.savings || "$^", "i"),
};
