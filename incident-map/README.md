# South East Plotting Table (Prototype)

Unofficial personal prototype for plotting call-sign counters on National Highways South East marker posts and slip roads.

## Modes

- **Demo / Local Mode (default)**: Runs with `localStorage` + `BroadcastChannel` (syncs across browser tabs on the same device). Nothing is published to the internet.
- **Shared Multi-Desk Mode (Supabase)**:
  1. Create a Supabase project and run `supabase/schema.sql` in the SQL Editor (creates `public.units` with Row-Level Security restricted to authenticated users and enables Realtime).
  2. Create email/password users in Supabase Auth.
  3. Set `supabaseUrl` and `supabaseAnonKey` in `config.js`.
  4. On load, the page requires email/password login and a desk name, then syncs all counters live across desks.

## Data Sources & Licences

- **Marker Posts**: National Highways Strategic Road Network Marker Posts via Data Mill North (Open Government Licence v3.0), filtered to South East National Highways roads.
- **Map & Slip Roads**: OpenStreetMap contributors (ODbL).
