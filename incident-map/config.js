// Configuration for South East Incident Plotting Table.
// Leave supabaseUrl and supabaseAnonKey empty/null to run in local DEMO mode.
// To enable shared live multi-desk sync with email/password login, set both values
// from your Supabase project (Project Settings -> API) and run supabase/schema.sql.
window.INCIDENT_MAP_CONFIG = {
  supabaseUrl: null,      // e.g. "https://xxxxxxxxxxxx.supabase.co"
  supabaseAnonKey: null,  // e.g. "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."
  defaultAutoClearHours: 12,
};
