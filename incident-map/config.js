// Configuration for South East Incident Plotting Table.
// With supabaseUrl and supabaseAnonKey set, the page runs in shared mode:
// email/password login (Supabase Auth) and live sync of counters and call signs across desks.
// Leave both empty/null to fall back to local DEMO mode.
// The publishable key below is public by design and safe in client code.
window.INCIDENT_MAP_CONFIG = {
  supabaseUrl: "https://rmvnnaowhflxenupioml.supabase.co",
  supabaseAnonKey: "sb_publishable_zW-BTfHtz83Df8mBMEti1Q_lm4bxsuK",
  defaultAutoClearHours: 12,
};
