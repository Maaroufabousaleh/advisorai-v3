export type Tone = 'positive' | 'info' | 'warning' | 'critical' | 'neutral'

export type DashboardEnvironment = 'paper_testnet' | 'live_locked'

export interface DashboardStatus {
  environment: DashboardEnvironment
  operating_mode: string
  kill_switch: string
  reconciliation: string
  data_freshness_seconds: number
  resource_headroom_gib: number
  last_ledger_event_at: string
  api_state: string
  synthetic: boolean
}

export interface DashboardMetric {
  key: string
  label: string
  value: string
  delta: string
  detail: string
  tone: Tone
}

export interface EquityPoint {
  at: string
  value: number
}

export interface ExposureRow {
  instrument: string
  asset_class: string
  side: string
  notional: string
  weight: string
  pnl: string
  tone: Tone
  mark: string
}

export interface RiskLimitView {
  key: string
  label: string
  used: string
  limit: string
  utilization_pct: number
  state: string
  policy: string
}

export interface DataQualityView {
  dataset: string
  freshness: string
  observations: string
  source_families: string
  state: string
  tone: Tone
  finding: string
}

export interface SourceHealthView {
  source_id: string
  symbol: string
  state: string
  last_event_age_seconds: number | null
  freshness: string
  reconnect_count: number
  sequence_gap_count: number
  disagreement_state: string
  snapshot_recovery_state: string
  actual_provider_identity: string
  fail_closed: boolean
}

export interface SecFactView {
  ticker: string
  concept: string
  taxonomy: string
  unit: string
  value: string
  period_end: string
  effective_at: string
  published_at: string
  first_available_at: string
  accession_number: string
  form: string
  fiscal_year: number | null
  fiscal_period: string | null
  frame: string | null
  vintage: string
  acceptance_filing_date_fallback: boolean
  restated_period: boolean
  previous_accession_number: string | null
  value_changed_from_previous: boolean | null
  source_url: string
  filing_index_url: string | null
}

export interface SecFactsView {
  ticker: string
  cik: string
  taxonomy: string
  concept: string
  unit: string
  source: string
  source_url: string
  acceptance_source_url: string
  retrieved_at: string
  normalized_sha256: string
  raw_sha256: string | null
  submissions_raw_sha256: string | null
  fact_count: number
  rendered_fact_count: number
  duplicate_rows_skipped: number
  view_duplicate_rows_skipped: number
  unusable_rows_skipped: number
  acceptance_fallback_count: number
  forms: Record<string, number>
  earliest_published_at: string | null
  latest_published_at: string | null
  period_end_range: [string, string] | null
  restated_period_count: number
  restated_periods: string[]
  max_gap_days: number | null
  max_gap_between: [string, string] | null
  coverage_note: string
  display_rights: string
  facts: SecFactView[]
}

export interface IncidentView {
  incident_id: string
  severity: string
  summary: string
  owner: string
  status: string
  opened: string
  tone: Tone
}

export interface MissionView {
  mission_id: string
  title: string
  mode: string
  state: string
  evidence: string
  confidence: string
  expires: string
  dissent: string
  tone: Tone
}

export interface ServiceView {
  name: string
  kind: string
  state: string
  owns: string
  latency: string
  tone: Tone
}

export interface AuditEventView {
  event_id: string
  at: string
  actor: string
  event_type: string
  summary: string
  hash: string
  tone: Tone
}

export interface LiveReadinessView {
  state: string
  passed_checks: number
  total_checks: number
  blockers: string[]
  approval: string
}

export interface SessionLifecycleView {
  session_id: string
  recovery_classification: string
  recovery_mode: string
  open_leases: number
  checkpoints: number
  data_gaps: number
  backfilled_gaps: number
  tone: Tone
}

export interface SessionTraceView {
  trace_id: string
  at: string
  component: string
  event: string
  severity: string
  mission_id: string | null
  config_hash: string | null
  session_id: string | null
  cycle_cutoffs: string[]
  checkpoint_hash: string | null
  outcome: string | null
  tone: Tone
}

export interface ResearchActivityView {
  decisions_recorded: number
  outcomes_recorded: number
  problems_open: number
  replays_passed: number
  proposals_recorded: number
  proposals_abstained: number
  tone: Tone
}

export interface DashboardOverview {
  schema_version: string
  as_of: string
  environment: DashboardEnvironment
  synthetic: boolean
  status: DashboardStatus
  metrics: DashboardMetric[]
  equity_curve: EquityPoint[]
  exposures: ExposureRow[]
  risk_limits: RiskLimitView[]
  data_quality: DataQualityView[]
  incidents: IncidentView[]
  missions: MissionView[]
  services: ServiceView[]
  audit: AuditEventView[]
  live_readiness: LiveReadinessView
  source_health: SourceHealthView[]
  sessions?: SessionLifecycleView[]
  research?: ResearchActivityView | null
}

export interface PaperOrderView {
  order_id: string
  instrument: string
  side: string
  quantity: string
  state: string
  idempotency_key: string
  tone: Tone
}

export interface PaperFillView {
  fill_id: string
  order_id: string
  quantity: string
  price: string
  tone: Tone
}

export interface LedgerChainView {
  total_events: number
  chain_hash: string
  chains: { namespace: string; events: string; head_hash: string }[]
  tone: Tone
}

export interface StrategyComparisonView {
  baseline_subject: string
  challenger_subject: string
  baseline_utility: string
  challenger_utility: string
  delta_utility: string
  shared_slices: number
  verdict: string
  beats_no_trade: boolean
  expiry_action: string
  tone: Tone
}

export interface PerformanceSliceView {
  asset: string
  regime: string
  horizon: string
  samples: number
  total_utility: string
  mean_utility: string
  win_rate: string
  max_drawdown: string
  total_cost: string
  expiry_action: string
  tone: Tone
}

export interface TraceLinkView {
  mission_id: string
  snapshot_id: string
  proposal_stance: string
  abstained: boolean
  risk_outcome: string
  order_ids: string[]
  fill_ids: string[]
  reconciled: boolean
  outcome_recorded: boolean
  net_utility: string
  tone: Tone
}

export interface ResearchRecordView {
  artifact_id: string
  record_type: string
  summary: string
  approved: boolean | null
  payload: Record<string, unknown>
}

export type CommandKind =
  | 'halt_paper'
  | 'resume_paper'
  | 'set_mode'
  | 'propose_config'
  | 'rollback_config'
  | 'refresh_data'

export interface CommandRequest {
  command: CommandKind
  idempotency_key: string
  reason: string
  confirmed: boolean
  step_up_token?: string
  requested_mode?: string
  config_patch?: Record<string, string>
}

export interface CommandReceipt {
  command_id: string
  command: CommandKind
  status: string
  message: string
  accepted_at: string
  safe_state: string
  audit_event_id: string
  requested_mode?: string | null
  config_patch?: Record<string, string> | null
  config_hash?: string | null
}

export interface AuthStatus {
  auth_required: boolean
  configured: boolean
  authenticated: boolean
  subject: string
}
