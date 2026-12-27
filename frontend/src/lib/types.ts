export const UserRole = { User: "user", Admin: "admin" } as const;
export type UserRole = (typeof UserRole)[keyof typeof UserRole];

export interface TierBand {
  min: number; // inclusive lower bound (0.5-5)
  label: string;
  color: string;
}

export interface UserOut {
  id: string; // UUID
  username: string;
  role: UserRole;
  is_active: boolean;
  can_download: boolean;
  can_upload: boolean;
  created_at: string;
  /** Demo-mode shared account — username/password changes are disabled. */
  is_demo?: boolean;
  /** OpenCC configuration applied to Simplified Chinese uploads. */
}

export type ZhConversion = "s2tw" | "s2twp";

/** A piece of a sample sentence: as written, with characters converted
 *  (s2tw), and with Mainland wording rewritten too (s2twp). */
export interface ZhConversionSegment {
  before: string;
  chars: string;
  phrases: string;
}

export interface ZhConversionPreview {
  /** A sentence of the book; null when nothing would change. */
  segments: ZhConversionSegment[] | null;
  /** Every reader's highlights in the book — the file is shared. */
  highlights: number;
}

export interface UserLibraryAccess {
  library_id: string;
  library_name: string;
  excluded: boolean;
  /** Accounts made from now on start out with it. */
  open_to_new_users: boolean;
}

export interface LibraryOut {
  id: string;
  name: string;
  description: string | null;
  cover_image: string | null;
  calibre_path: string | null;
  /** Accounts made from now on start out seeing it. */
  open_to_new_users: boolean;
  // (null once the account that made it is gone)
  created_by: string | null;
  created_at: string;
  // Sent with the list of libraries; one library fetched alone has
  // neither.
  book_count?: number;
  preview_book_ids?: string[];
}

export interface BookTag {
  id: string;
  tag: string;
  label: string;
  label_hans: string;
  category: "genre" | "subgenre" | "mood" | "theme" | "trope";
  source: string;
  confidence: number;
}

export interface BookOut {
  id: string;
  file_size: number | null; // null = physical book (no file)
  format: string;
  cover_path: string | null;
  epub_title: string | null;
  epub_authors: string[] | null;
  epub_publisher: string | null;
  epub_language: string | null;
  epub_isbn: string | null;
  epub_description: string | null;
  epub_published_date: string | null;
  epub_series: string | null;
  epub_series_index: number | null;
  epub_tags: string[] | null;
  title: string | null;
  authors: string[] | null;
  publisher: string | null;
  description: string | null;
  published_date: string | null;
  series: string | null;
  series_index: number | null;
  tags: string[] | null;
  // Per-field provenance: {"description": "readmoo", "title": "manual"}
  field_sources: Record<string, string> | null;
  word_count: number | null;
  is_image_book: boolean | null;
  /** A copy as uploaded is kept apart from the EPUB that is read. */
  has_original?: boolean;
  /** Upload responses only: reads as Simplified Chinese, not converted. */
  zh_simplified?: boolean;
  /** This user may convert the book to Traditional Chinese, if it is of
   *  a kind that can be. Told by the book's own address and the lists. */
  can_convert_zh?: boolean;
  /** Per-spine-section text sizes; the reader interpolates reading
   *  percentage from these. Null until text extraction has run. */
  section_weights?: number[] | null;
  has_unresolved_reports: boolean;
  display_title: string | null;
  display_authors: string[] | null;
  display_series: string | null;
  display_series_index: number | null;
  display_tags: string[] | null;
  book_tags?: BookTag[];
  work_id: string | null;
  edition_count: number | null;
  popularity_score: number;
  calibre_id: number | null;
  calibre_added_at: string | null;
  added_by: string | null;
  created_at: string;
  updated_at: string;
  library_id: string | null;
  library_names: string[];
}

export interface SeriesOut {
  series_key: string;
  series_name: string;
  library_id: string;
  library_name: string | null;
  book_count: number;
  read_count: number;
  rating: number | null;
  notes: string | null;
  cover_book: BookOut | null;
}

// One unit in the collapsed library view: a whole series or a lone book.
export type GroupedItem =
  | { type: "series"; series: SeriesOut; book?: null }
  | { type: "book"; book: BookWithInteractionOut; series?: null };

export interface PaginatedGrouped {
  items: GroupedItem[];
  total: number;
}

export interface WorkBookBrief {
  id: string;
  display_title: string | null;
  display_authors: string[] | null;
  cover_path: string | null;
  epub_isbn: string | null;
  metadata_count: number;
  created_at: string;
}

export interface WorkOut {
  id: string;
  title: string;
  authors: string[] | null;
  primary_book_id: string | null;
  books: WorkBookBrief[];
  created_at: string;
}

export interface DuplicateGroup {
  books: WorkBookBrief[];
  match_method: string;
}

export interface DuplicateSuggestionsOut {
  groups: DuplicateGroup[];
  total_books_scanned: number;
  truncated: boolean;
}

export interface SeriesBookBrief {
  id: string;
  title: string | null;
  authors: string[] | null;
  cover_path: string | null;
  series_index: number | null;
}

export interface SeriesProgress {
  total_in_library: number;
  max_series_index: number | null;
  read_count: number;
}

export interface SeriesNeighborsOut {
  series_name: string | null;
  current_index: number | null;
  next: SeriesBookBrief | null;
  previous: SeriesBookBrief | null;
  progress: SeriesProgress | null;
}

export interface TagBrowseSection {
  tag: string;
  label: string;
  label_hans: string;
  category: string;
  book_count: number;
  books: BookWithInteractionOut[];
}

export interface PaginatedBooks {
  items: BookOut[];
  total: number;
}

export interface BookWithInteractionOut extends BookOut {
  reading_status: ReadingStatus | null;
  is_favorite: boolean;
  user_rating: number | null;
  reading_percentage: number | null;
  last_read_at: string | null;
  seed_book_id?: string | null;
  seed_book_title?: string | null;
}

export interface PaginatedBooksWithInteraction {
  items: BookWithInteractionOut[];
  total: number;
  /** Where the page starts in the whole list (with `around`, where the
   *  server chose to start it). */
  offset?: number;
  /** The `around` book's place in the whole list; null when not in it. */
  around_index?: number | null;
}

export interface BookshelfOut {
  id: string;
  user_id: string;
  name: string;
  description: string | null;
  created_at: string;
  // Sent with the list of shelves; one shelf fetched alone has neither.
  book_count?: number;
  preview_book_ids?: string[];
}

export interface ExternalMetadataOut {
  id: string;
  book_id: string;
  source: string;
  source_url: string | null;
  rating: number | null;
  rating_count: number | null;
  reviews: Array<{ content: string; author?: string; rating?: number }> | null;
  // The archived BookRecord — per-field version candidates for the
  // edit-metadata page. null = row exists but nothing fetched yet.
  record: MetadataRecord | null;
  fetched_at: string;
}

// BookRecord as stored in the record store / returned by lookups.
export interface MetadataRecord {
  source_url?: string | null;
  title?: string | null;
  authors?: string[];
  publisher?: string | null;
  description?: string | null;
  published_date?: string | null;
  language?: string | null;
  cover_url?: string | null;
  tags?: string[];
}

export interface HighlightOut {
  id: string;
  book_id: string;
  user_id: string;
  cfi_range: string;
  text: string;
  color: string;
  note: string | null;
  prefix?: string | null;
  suffix?: string | null;
  section_index?: number | null;
  created_at: string;
  updated_at: string;
}

export interface KosyncMarkerOut {
  percentage: number | null;
  device: string | null;
  section_index?: number | null;
  // Raw device xpointer (when it parsed as an EPUB path) — resolved
  // through the section DOM for a paragraph-level jump.
  xpointer?: string | null;
  synced_at: string | null;
}

export interface ProgressOut {
  cfi: string | null;
  percentage: number | null;
  current_page: number | null;
  font_size: number | null;
  section_index: number | null;
  section_page: number | null;
  section_page_counts: number[] | null;
  total_pages: number | null;
  last_read_at: string | null;
  kosync: KosyncMarkerOut | null;
}

// --- Device sync (local books ↔ server) ---

/** Highlight as the sync endpoint speaks it: HighlightOut plus the
 *  tombstone; timestamps are client-authoritative on the way in. */
export type HighlightSyncOut = HighlightOut & { deleted_at: string | null };

export interface SyncProgressIn {
  cfi: string;
  percentage?: number | null;
  current_page?: number;
  font_size?: number;
  section_index?: number;
  section_page?: number;
  section_page_counts?: number[];
  total_pages?: number;
  xpointer?: string | null;
  last_read_at: string;
}

/** Manually-edited interaction fields, each group under its own LWW
 *  stamp. A group is only merged when its stamp is present — send just
 *  the groups the user actually touched on-device. */
export interface SyncInteractionIn {
  reading_status?: ReadingStatus | null;
  started_at?: string | null;
  finished_at?: string | null;
  status_updated_at?: string | null;
  rating?: number | null;
  rating_updated_at?: string | null;
  is_favorite?: boolean | null;
  favorite_updated_at?: string | null;
  notes?: string | null;
  notes_updated_at?: string | null;
}

export interface SyncInteractionOut {
  reading_status: ReadingStatus | null;
  started_at: string | null;
  finished_at: string | null;
  status_updated_at: string | null;
  rating: number | null;
  rating_updated_at: string | null;
  is_favorite: boolean;
  favorite_updated_at: string | null;
  notes: string | null;
  notes_updated_at: string | null;
}

export interface BookSyncRequest {
  progress: SyncProgressIn | null;
  highlights: HighlightSyncOut[];
  interaction?: SyncInteractionIn | null;
}

export interface BookSyncResponse {
  /** Post-merge reading_progress dict, verbatim (carries the kosync
   *  device marker when the server side won). */
  progress: (ProgressOut & { xpointer?: string }) | null;
  highlights: HighlightSyncOut[];
  /** Null only when the user never interacted with the book. */
  interaction: SyncInteractionOut | null;
}

export type ReadingStatus =
  "want_to_read" | "currently_reading" | "read" | "did_not_finish";

export interface MetadataSourceOut {
  name: string;
  label: string;
  kind: string;
  locale: string | null;
  accepts: string[];
  provides: string[];
  enabled: boolean;
  in_job: boolean;
  configured: boolean;
  setting_keys: string[];
  secret_setting_keys: string[];
  key_url: string | null;
  url_prefix: string | null;
  id_pattern: string | null;
  id_hint: string | null;
}

export interface MetadataSourcesOut {
  sources: MetadataSourceOut[];
}

export interface MetadataSourceStats {
  books_found: number;
  books_not_found: number;
  last_fetched_at: string | null;
  cooldown_seconds: number | null;
  last_success_at: string | null;
  last_error_at: string | null;
  last_error: string | null;
  last_ratelimited_at: string | null;
  consecutive_failures: number;
  blocked: BlockedHost | null;
}

export interface MetadataSourceStatsOut {
  stats: Record<string, MetadataSourceStats>;
}

export interface MetadataSearchCandidate {
  source: string;
  label: string;
  // Opaque — echoed back as metadata-lookup's `ref` on pick.
  ref: string;
  title: string;
  authors: string[];
  url: string | null;
  publisher: string | null;
  published_date: string | null;
  cover_url: string | null;
}

export interface MetadataSearchOut {
  candidates: MetadataSearchCandidate[];
  blocked: BlockedSource[];
}

export interface IsbnSourceResult {
  source: string;
  label: string;
  title: string | null;
  authors: string[];
  publisher: string | null;
  description: string | null;
  published_date: string | null;
  language: string | null;
  cover_url: string | null;
  tags: string[];
  // The source's own page for this book — clickable provenance.
  url: string | null;
}

export interface IsbnCoverCandidate {
  source: string;
  label: string;
  url: string;
}

/** A source that was not asked: the server may not connect to a host it
 *  needs. */
export interface BlockedSource {
  source: string;
  label: string;
  host: string;
  reason: BlockedReason;
}

export type BlockedReason = "private" | "never" | "plain";

export interface BlockedHost {
  host: string;
  reason: BlockedReason;
  addresses: string[];
  wanted_by: { kind: "catalog" | "cover" | "source"; name: string | null }[];
  at: string;
}

/** What the server may reach on its private network, and what it was kept
 *  from lately. */
export interface OutboundAccess {
  allowed: string[];
  blocked: BlockedHost[];
}

export interface IsbnLookupOut {
  results: IsbnSourceResult[];
  covers: IsbnCoverCandidate[];
  blocked: BlockedSource[];
}

export interface InteractionOut {
  rating: number | null;
  is_favorite: boolean;
  reading_progress: ProgressOut | null;
  reading_status: ReadingStatus | null;
  started_at: string | null;
  finished_at: string | null;
  notes: string | null;
  updated_at: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
}

/** What a device that has signed in keeps. */
export interface NewLogin {
  access_token: string;
  refresh_token: string;
  device_token: string;
}

export interface LoginResponse extends NewLogin {
  id: string;
  username: string;
  role: UserRole;
  is_active: boolean;
  can_download: boolean;
  can_upload: boolean;
  is_demo?: boolean;
}

export interface IllustrationOut {
  id: string;
  user_id: string;
  book_id: string;
  cfi_range: string;
  text: string;
  style_prompt: string | null;
  custom_prompt: string | null;
  status: "pending" | "generating" | "completed" | "failed";
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface StylePromptOut {
  key: string;
  label: string;
  description: string;
}

export interface EpubImageInfo {
  path: string;
  name: string;
}

export interface ReferenceImageInput {
  source: "epub" | "illustration";
  path: string;
}

export interface AdminStats {
  users: number;
  books: number;
  libraries: number;
}

export interface AdminSettings {
  registration_enabled: string;
  timezone: string;
  calibre_base_dir: string;
  gemini_api_key: string;
  openai_api_key: string;
  openai_base_url: string;
  companion_provider: string;
  companion_model: string;
  tag_provider: string;
  tag_model: string;
  image_provider: string;
  image_model: string;
  embedding_provider: string;
  embedding_model: string;
  embedding_api_url: string;
  embedding_api_key: string;
  // Metadata plugins contribute their own keys (enabled toggles,
  // credentials, the job source list) — the registry defines them.
  [key: string]: string;
}

export interface AiStatus {
  companion: boolean;
  tag: boolean;
  image: boolean;
  embedding: boolean;
}

export interface RecapSection {
  spine_index: number;
  title: string | null;
  summary: string;
}

export interface RecapOut {
  sections: RecapSection[];
  // Whether the book has stored summaries at all — tells "nothing
  // generated yet" apart from "still at the start".
  has_any: boolean;
  // Missing sections before the reading position were enqueued for
  // generation — poll while true.
  generating: boolean;
}

export interface ApiToken {
  id: string;
  name: string;
  token_prefix: string;
  created_at: string;
  last_used_at: string | null;
}

export interface ApiTokenCreated extends ApiToken {
  // The plaintext token — returned exactly once, at creation.
  token: string;
}

export interface CalibreLibraryInfo {
  path: string;
  name: string;
  calibre_book_count: number | null;
  linked: boolean;
  library_id: string | null;
  library_name: string | null;
  auto_sync: boolean | null;
  last_synced_at: string | null;
}

export interface CalibreSyncStatus {
  status: "running" | "completed" | "failed";
  total: number;
  processed: number;
  added: number;
  updated: number;
  unchanged: number;
  skipped: number;
  errors: string[];
  /** "copy": the library is being copied in, not synced. */
  mode?: "sync" | "copy";
  /** Why a copy stopped before changing anything. */
  reason?: "unreadable" | "space";
  unreadable?: string[];
  unreadable_count?: number;
  bytes_needed?: number;
  bytes_free?: number;
}

export interface CalibreCopyPreview {
  book_count: number;
  bytes_needed: number;
  bytes_free: number;
  unreadable_count: number;
}

export interface CalibreLibraryStatus {
  library_id: string;
  library_name: string;
  /** Null once the library has been copied in. */
  calibre_path: string | null;
  calibre_book_count: number | null;
  imported_book_count: number | null;
  auto_sync: boolean;
  last_synced_at: string | null;
  sync: CalibreSyncStatus | null;
}

export interface CompanionMessageOut {
  id: string;
  role: "user" | "assistant";
  content: string;
  selected_text: string | null;
  cfi_range: string | null;
  created_at: string;
}

export interface CompanionConversationSummary {
  id: string;
  book_id: string;
  title: string | null;
  created_at: string;
  updated_at: string;
}

export interface JobStatus {
  key: string;
  label: string;
  description: string;
  total: number;
  missing: number;
  blocked: number;
  blocked_label: string;
  pending: number;
  requires_ai: boolean;
  resume_at: string | null;
  blocked_sources: BlockedSource[];
}

export interface AllJobsResponse {
  jobs: JobStatus[];
}

export interface CompanionConversationOut {
  id: string;
  book_id: string;
  title: string | null;
  messages: CompanionMessageOut[];
  created_at: string;
}

export interface ReadingStats {
  current_streak: number;
  longest_streak: number;
  today_seconds: number;
  goal_seconds: number | null;
}

export interface LlmUsageByFeature {
  feature: string;
  provider: string;
  model: string;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  call_count: number;
  estimated_cost: number;
}

export interface LlmUsageByDay {
  day: string;
  feature: string;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  call_count: number;
}

export interface LlmUsageByUser {
  username: string;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  call_count: number;
}

export interface LlmUsageResponse {
  period: string;
  since: string;
  by_feature: LlmUsageByFeature[];
  by_user: LlmUsageByUser[];
  by_day: LlmUsageByDay[];
  totals: {
    input_tokens: number;
    output_tokens: number;
    total_tokens: number;
    call_count: number;
    estimated_cost: number;
  };
}

export interface BookReport {
  id: string;
  book_id: string;
  reported_by: string | null;
  issue_type: string;
  description: string | null;
  resolved: boolean;
  resolved_by: string | null;
  created_at: string;
  resolved_at: string | null;
  book_title: string | null;
  book_cover: string | null;
  reporter_name: string | null;
}
