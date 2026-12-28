// Typed client for the API (backend/app/schemas/public.py).

export type AxisScore = { label: string; probability: number };

export type AxisScores = {
  scorer_version: string;
  sentiment: AxisScore;
  confidence: AxisScore;
  risk: AxisScore;
  forward_guidance: AxisScore;
};

export type CompanySummary = {
  ticker: string;
  name: string;
  sector: string | null;
  disclosure_count: number;
  latest_disclosure_at: string | null;
};

export type CompanyDetail = CompanySummary & {
  own_disclosure_count: number;
  first_disclosure_at: string | null;
};

export type Drift = {
  score: number; // cosine distance to the closest earlier own filing in the category
  flagged: boolean;
  prior_disclosure_id: string;
};

export type DriftDetail = Drift & {
  prior_kap_disclosure_index: number;
  prior_published_at: string;
  prior_subject: string | null;
};

export type TimelineItem = {
  disclosure_id: string;
  kap_disclosure_index: number;
  published_at: string;
  category: string;
  subject: string | null;
  summary: string | null;
  filer_name: string;
  own_filing: boolean;
  source_url: string;
  scores: AxisScores | null;
  drift: Drift | null;
};

export type PhraseMatch = {
  kind: "risk" | "positive" | "hedge";
  phrase: string;
  weight: number;
};

export type SentenceAttribution = {
  index: number;
  text: string;
  attribution: number;
  phrases: PhraseMatch[];
};

export type TextChange = {
  comparison: "previous" | "year_ago";
  compared_to_id: string;
  compared_to_kap_disclosure_index: number;
  compared_to_published_at: string;
  /** "2026/6 aylık konsolide rapor" */
  compared_to_label: string | null;
  prose_sentences: number;
  unchanged: number;
  edited: number;
  new_count: number;
  removed_count: number;
  new_share: number;
  flagged_new: { text: string; risk: number; hedge: number }[];
  highlights: string[];
};

/** Why a report has no comparison. */
export type ChangeNote =
  | "first"
  | "missing"
  | "waiting"
  | "unread"
  | "superseded"
  | "unidentified"
  | "language";

export type DisclosureDetail = Omit<TimelineItem, "drift"> & {
  kap_class: string | null;
  drift: DriftDetail | null;
  sentences: SentenceAttribution[];
  changes: TextChange[];
  change_note: ChangeNote | null;
  relevance: Relevance;
  lead: string | null;
  explain: string | null;
  events: EventTag[];
  /** false: only the listing was imported, without the text */
  has_text: boolean;
  file: EventFileRef | null; // the development it is a step of
};

/** One company's disclosures about one matter, oldest first. */
export type EventFile = {
  file_id: string;
  family: string;
  family_label: string;
  title: string | null; // the first disclosure's own title
  filer_name: string; // who wrote that title
  severity: EventSeverity;
  first_at: string;
  latest_at: string;
  count: number;
  notable: number;
  recurring_type: string | null; // recurring notices are grouped by type and month
  recurring_label: string | null;
  month: string | null;
  previous_file_id: string | null; // the earlier development it continues
  disclosure_ids: string[];
};

export type EventStepRef = {
  disclosure_id: string;
  published_at: string;
  title: string | null;
};

export type EventFileRef = {
  file_id: string;
  title: string | null;
  filer_name: string;
  count: number;
  first_at: string;
  latest_at: string;
  /** 1-based */
  position: number;
  steps: EventStepRef[];
};

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
    options?: { cause?: unknown },
  ) {
    super(message, options);
  }
}

/** undici reports transport failures as TypeError("fetch failed"). */
function isNetworkFailure(error: unknown): boolean {
  return error instanceof TypeError && error.message === "fetch failed";
}

const SERVER_BASE = process.env.API_URL ?? "http://localhost:8000/api/v1";

async function get<T>(path: string, base: string): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${base}${path}`, {
      headers: { Accept: "application/json" },
    });
  } catch (error) {
    // anything else, such as the rejection Next.js uses to end a prerender, must reach React
    if (!isNetworkFailure(error)) throw error;
    console.error(
      `API unreachable: GET ${base}${path}`,
      (error as Error).cause,
    );
    throw new ApiError(0, "Veri sunucusuna ulaşılamadı.", { cause: error });
  }
  if (!response.ok) {
    const problem = await response.json().catch(() => null);
    throw new ApiError(
      response.status,
      problem?.detail ?? problem?.title ?? response.statusText,
    );
  }
  return (await response.json()) as T;
}

const ticker = (t: string) => encodeURIComponent(t.toUpperCase());

/** Turns an API error into ``fallback`` and rethrows everything else. */
export const onApiError =
  <T>(fallback: T) =>
  (error: unknown): T => {
    if (error instanceof ApiError) return fallback;
    throw error;
  };

export type EventSeverity = "high" | "medium" | "recurring";

export type RadarItem = {
  disclosure_id: string;
  kap_disclosure_index: number;
  published_at: string;
  subject: string | null;
  summary: string | null;
  filer_name: string;
  own_filing: boolean;
  relevance: Relevance | null;
  lead: string | null;
  explain: string | null;
  events: EventTag[];
  file_id: string | null;
};

export type UnusualMonth = {
  type: string;
  label: string;
  count_noun: string | null;
  meaning: string | null;
  month: string; // YYYY-MM, Istanbul
  count: number;
  market_typical: number;
  peer_count: number;
};

export type StatusLine = {
  key: "measure" | "audit" | "report" | "developments";
  label: string;
  state: string;
  text: string;
  sources: {
    role: "measure" | "report" | "extension";
    disclosure_id: string;
    kap_disclosure_index: number;
    published_at: string;
  }[];
  notes: string[];
};

export type CompanyStatus = {
  ticker: string;
  as_of: string;
  lines: StatusLine[];
};

export type Radar = {
  ticker: string;
  rules_version: string;
  families: { key: string; label: string }[];
  items: RadarItem[];
  unusual: UnusualMonth[];
  files: EventFile[];
};

export type ChangeItem = {
  disclosure_id: string;
  kap_disclosure_index: number;
  published_at: string;
  subject: string;
  comparison: "previous" | "year_ago";
  /** "2026/6 aylık konsolide rapor" */
  label: string | null;
  compared_to_published_at: string;
  compared_to_label: string | null;
  prose_sentences: number;
  unchanged: number;
  edited: number;
  new_count: number;
  removed_count: number;
  new_share: number;
  flagged_count: number;
  highlights: string[];
};

export type PendingReport = {
  disclosure_id: string;
  published_at: string;
  subject: string;
  label: string | null;
  note: "first" | "missing" | "waiting" | "unread" | "unidentified";
};

export type Relevance = "own" | "about" | "listed" | "routine";

export type EventTag = {
  type: string;
  label: string;
  severity: EventSeverity;
  family: string;
  meaning: string | null;
  /** headings for the company's own filing; lib/story picks one by id */
  sentences_own: string[] | null;
  /** headings for another's filing; {filer} is filled in by lib/story */
  sentences_other: string[] | null;
};

export type OverviewEvent = {
  disclosure_id: string;
  kap_disclosure_index: number;
  published_at: string;
  summary: string | null;
  subject: string | null;
  filer_name: string;
  own_filing: boolean;
  labels: string[];
  families: string[];
  high: boolean;
  events: EventTag[];
  lead: string | null;
  explain: string | null;
  file_id: string | null;
};

export type Overview = {
  ticker: string;
  name: string;
  anchor: string;
  recent_from: string;
  before_from: string;
  covered_from: string;
  recent_total: number; // disclosures with a notable event
  before_total: number;
  recent_files: number; // the developments they belong to
  before_files: number;
  families: { key: string; label: string; recent: number; before: number }[];
  latest_high: OverviewEvent | null;
  latest_events: OverviewEvent[];
  main_event: OverviewEvent | null;
  list_from: string | null;
  /** From here on every disclosure has its text. */
  text_from: string | null;
  unusual: UnusualMonth[];
  report: {
    subject: string;
    disclosure_id: string;
    published_at: string;
    new_share: number;
    new_count: number;
    prose_sentences: number;
    flagged_count: number;
    previous_new_share: number | null;
    compared_to_label: string | null;
    highlights: string[];
  } | null;
  latest_files: EventFile[];
};

export type DisclosureRow = {
  disclosure_id: string;
  kap_disclosure_index: number;
  published_at: string;
  subject: string | null;
  summary: string | null;
  filer_name: string;
  own_filing: boolean;
  relevance: Relevance;
  lead: string | null;
  explain: string | null;
  events: EventTag[];
  risk: AxisScore | null;
  source_url: string;
};

export type DisclosurePage = {
  items: DisclosureRow[];
  total: number;
  page: number;
  page_size: number;
  counts: Record<Relevance, number>;
};

export type MarketEvent = {
  disclosure_id: string;
  kap_disclosure_index: number;
  published_at: string;
  subject: string | null;
  summary: string | null;
  filer_name: string;
  own_filing: boolean;
  labels: string[];
  families: string[];
  events: EventTag[];
  lead: string | null;
  explain: string | null;
  companies: { ticker: string; name: string }[];
  file_id: string;
  file_title: string | null;
  file_filer_name: string;
  file_count: number;
  file_first_at: string;
};

export type MarketFeed = {
  since: string;
  until: string;
  items: MarketEvent[];
  active_companies: {
    ticker: string;
    name: string;
    count: number;
    disclosures: number;
  }[];
};

export type DisclosureFilters = {
  relevance?: Relevance[];
  family?: string;
  severity?: "high";
  page?: number;
};

export type MarketStatus = {
  latest_published: string | null;
  latest_ingested: string | null;
  since: string;
  until: string;
  scanned: number;
  notable: number;
  notable_files: number;
  notable_links: number; // notable disclosures per company page
  companies_filing: number;
  covered_companies: number;
  total_companies: number;
  scanned_90: number; // disclosures stored for the last 90 days
  without_text_90: number; // of those, imported without their text
  as_of: string;
};

export type MarketTopItem = {
  company: { ticker: string; name: string };
  disclosure_id: string;
  kap_disclosure_index: number;
  published_at: string;
  summary: string | null; // KAP's one-line title of that step
  subject: string | null;
  filer_name: string;
  own_filing: boolean;
  events: EventTag[];
  explain: string | null;
  file_id: string;
  file_count: number;
  file_first_at: string;
  file_latest_at: string;
};

export type MarketTop = {
  since: string;
  until: string;
  items: MarketTopItem[];
};

export type MarketWeekly = {
  weeks: {
    start: string;
    total: number;
    by_family: Record<string, number>;
    files: number; // developments with a notable disclosure in the week
    files_by_family: Record<string, number>;
    links: number; // notable disclosures per company page: the açıklama beside files
  }[];
  baseline: number;
  files_baseline: number;
  families: { key: string; label: string }[];
};

export type UnusualCompany = {
  ticker: string;
  name: string;
  type: string;
  label: string;
  month: string;
  count: number;
  market_typical: number;
  peer_count: number;
  count_noun: string | null;
};

export type TraderKind = "institution" | "person_or_company";
export type Trade = {
  disclosure_id: string;
  published_at: string;
  day: string | null;
  trader: string | null;
  kind: TraderKind | null;
  bought: number | null;
  sold: number | null;
  stake_before: number | null;
  stake_after: number | null;
};
export type Trader = {
  trader: string;
  kind: TraderKind | null;
  notices: number;
  notices_with_figures: number;
  bought: number;
  sold: number;
  last_stake: number | null;
  last_at: string;
  /** the day of the last trade, or the notice's when it names none */
  last_day: string;
};
export type Trades = {
  ticker: string;
  since: string;
  meaning: string;
  items: Trade[];
  traders: Trader[];
};

export type Prices = {
  ticker: string;
  source: string;
  points: { day: string; close: number; index: number | null }[];
  markers: { day: string; disclosure_ids: string[]; labels: string[] }[];
};
export type Study = {
  type: string;
  label: string;
  window: "short" | "week";
  events: number;
  companies: number;
  top_company: string;
  top_share: number;
  top_month: string;
  month_share: number;
  median: number;
  lower: number;
  upper: number;
  negative_share: number;
};

export type ScreenerQuestion = {
  key: string;
  group: string;
  title: string;
  /** "{n} şirkette ..." */
  sentence: string;
  rule: string;
  /** yip: a move into the watchlist market; measure: an exchange measure in force; extension:
   * extra time granted for a report */
  kind: "events" | "yip" | "measure" | "extension";
  types: string[];
  /** some of its types are told only by a filing's text */
  lower_bound: boolean;
  /** a state on the as-of day, not a period */
  stateful: boolean;
  companies_30: number;
  companies_90: number;
  /** a filing without text could add to the count */
  at_least_30: boolean;
  at_least_90: boolean;
};

export type ScreenerIndex = {
  until: string;
  since_30: string;
  since_90: string;
  /** many filings of the last 90 days have no text yet */
  texts_pending: boolean;
  groups: { key: string; label: string }[];
  items: ScreenerQuestion[];
};

export type SearchRow = {
  company: { ticker: string; name: string };
  disclosure_id: string;
  kap_disclosure_index: number;
  published_at: string;
  title: string | null;
  subject: string | null;
  filer_name: string;
  own_filing: boolean;
  events: EventTag[];
  explain: string | null;
  /** a state list's own line for the row ("Brüt takas, 29 Aralık'a kadar") */
  line: string | null;
  file_id: string;
  file_count: number;
  file_first_at: string;
  file_latest_at: string;
};

export type SearchPage = {
  since: string;
  until: string;
  days: number;
  sort: "date" | "ticker";
  total: number;
  items: SearchRow[];
  next_cursor: string | null;
};

export type SearchParams = {
  types: string[];
  days: 30 | 90;
  sort: "date" | "ticker";
  limit: number;
  cursor?: string;
};

export type ListParams = {
  question: string;
  days: 30 | 90;
  sort: "date" | "ticker";
  limit: number;
  cursor?: string;
};

/** Days are Istanbul days, "2026-09-30". */
export type SeasonPeriod = { period_end: string; filed: number };
export type SeasonPeriods = {
  as_of: string;
  items: SeasonPeriod[];
};
export type SeasonExtension = {
  ticker: string;
  name: string;
  extended_to: string; // SPK's last day, inclusive
  notice_day: string;
  report_day: string | null; // the day the report arrived after the first notice
  /** within: on or before extended_to; after: later; before_notice: the report came before
   * any notice; none: no report yet */
  outcome: "within" | "after" | "before_notice" | "none";
};
export type SeasonNotYet = {
  ticker: string;
  name: string;
  last_year_day: string;
  extended_to: string | null;
  notice_day: string | null;
};
export type Season = {
  period_end: string | null; // null: no period has a report yet
  as_of: string;
  filed: number;
  by_day: { day: string; companies: number }[];
  busiest: { day: string; companies: number } | null;
  kap_marked: number;
  extension_counts: {
    total: number;
    within: number;
    after: number;
    before_notice: number;
    none: number;
  };
  extensions: SeasonExtension[];
  not_yet: { total: number; items: SeasonNotYet[] }; // items empty while list_open is false
  // opens once half of last year's filers (list_base) have reported (list_filed)
  list_open: boolean;
  list_base: number;
  list_filed: number;
};
export type CompanyReportPeriod = {
  period_end: string;
  report_day: string | null;
  kap_marked: boolean;
  extended_to: string | null;
  notice_day: string | null;
  last_year_day: string | null;
};

export const api = {
  company: (t: string) =>
    get<CompanyDetail>(`/companies/${ticker(t)}`, SERVER_BASE),
  prices: (t: string) =>
    get<Prices>(`/companies/${ticker(t)}/prices`, SERVER_BASE),
  eventStudy: () => get<Study[]>("/market/event-study", SERVER_BASE),
  trades: (t: string) =>
    get<Trades>(`/companies/${ticker(t)}/trades`, SERVER_BASE),
  changes: (t: string) =>
    get<{ ticker: string; items: ChangeItem[]; pending: PendingReport[] }>(
      `/companies/${ticker(t)}/changes`,
      SERVER_BASE,
    ),
  status: (t: string) =>
    get<CompanyStatus>(`/companies/${ticker(t)}/status`, SERVER_BASE),
  overview: (t: string) =>
    get<Overview>(`/companies/${ticker(t)}/overview`, SERVER_BASE),
  disclosures: (t: string, filters: DisclosureFilters) => {
    const q = new URLSearchParams();
    for (const r of filters.relevance ?? []) q.append("relevance", r);
    if (filters.family) q.set("family", filters.family);
    if (filters.severity) q.set("severity", filters.severity);
    if (filters.page) q.set("page", String(filters.page));
    const qs = q.toString();
    return get<DisclosurePage>(
      `/companies/${ticker(t)}/disclosures${qs ? `?${qs}` : ""}`,
      SERVER_BASE,
    );
  },
  market: (days: number) =>
    get<MarketFeed>(`/events/recent?days=${days}&limit=40`, SERVER_BASE),
  marketTop: (days: number) =>
    get<MarketTop>(`/market/top?days=${days}&limit=5`, SERVER_BASE),
  marketStatus: (days: number) =>
    get<MarketStatus>(`/market/status?days=${days}`, SERVER_BASE),
  marketWeekly: () => get<MarketWeekly>("/market/weekly?weeks=13", SERVER_BASE),
  marketUnusual: () =>
    get<UnusualCompany[]>("/market/unusual?months=2", SERVER_BASE),
  seasonPeriods: () => get<SeasonPeriods>("/reports/periods", SERVER_BASE),
  season: (periodEnd: string | null) =>
    get<Season>(
      `/reports/season${periodEnd ? `?period_end=${encodeURIComponent(periodEnd)}` : ""}`,
      SERVER_BASE,
    ),
  companyReportPeriods: (t: string) =>
    get<{
      ticker: string;
      as_of: string;
      items: CompanyReportPeriod[];
    }>(`/companies/${ticker(t)}/report-periods`, SERVER_BASE),
  screenerQuestions: () =>
    get<ScreenerIndex>("/screener/questions", SERVER_BASE),
  eventSearch: (p: SearchParams) => {
    const q = new URLSearchParams();
    for (const t of p.types) q.append("types", t);
    q.set("days", String(p.days));
    q.set("sort", p.sort);
    q.set("limit", String(p.limit));
    if (p.cursor) q.set("cursor", p.cursor);
    return get<SearchPage>(`/events/search?${q}`, SERVER_BASE);
  },
  screenerList: (p: ListParams) => {
    const q = new URLSearchParams({
      question: p.question,
      days: String(p.days),
      sort: p.sort,
      limit: String(p.limit),
    });
    if (p.cursor) q.set("cursor", p.cursor);
    return get<SearchPage>(`/screener/list?${q}`, SERVER_BASE);
  },
  events: (t: string) =>
    get<Radar>(`/companies/${ticker(t)}/events`, SERVER_BASE),
  disclosureFor: (t: string, id: string) =>
    get<DisclosureDetail>(
      `/companies/${ticker(t)}/disclosures/${encodeURIComponent(id)}`,
      SERVER_BASE,
    ),
};
