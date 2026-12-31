export interface BinaryStatus {
  name: string;
  available: boolean;
  path: string | null;
  expected_path: string;
  download_hint: string;
}

export interface HealthResponse {
  app_name: string;
  app_version?: string;
  status: "ok";
  pid?: number;
  data_dir?: string;
  binaries: Record<string, BinaryStatus>;
}

export interface ShutdownResponse {
  app_name: string;
  status: "shutting_down";
}

export interface RestartResponse {
  app_name: string;
  status: "restarting";
}

export interface LibraryFolder {
  id: number;
  library_id: number;
  path: string;
  created_at: string;
}

export type LibraryViewMode = "flat" | "folders";

export interface Library {
  id: number;
  name: string;
  auto_seed_channel: boolean;
  auto_seed_category: boolean;
  view_mode: LibraryViewMode;
  sort_order: number | null;
  folders: LibraryFolder[];
  video_count: number;
  missing_count: number;
  created_at: string;
  updated_at: string;
}

export interface LibraryCreatePayload {
  name: string;
  folders: string[];
  auto_seed_channel: boolean;
  auto_seed_category: boolean;
  view_mode?: LibraryViewMode;
}

export interface LibraryUpdatePayload {
  name?: string;
  folders?: string[];
  auto_seed_channel?: boolean;
  auto_seed_category?: boolean;
  view_mode?: LibraryViewMode;
}

export interface ReorderLibrariesPayload {
  ordered_library_ids: number[];
}

export type ScanState = "idle" | "running" | "completed" | "failed";

export interface ScanStartPayload {
  auto_seed_channel?: boolean;
  auto_seed_category?: boolean;
}

export interface ScanStatus {
  library_id: number;
  state: ScanState;
  phase: string;
  total_files: number;
  processed_files: number;
  added: number;
  updated: number;
  relinked: number;
  unchanged: number;
  missing: number;
  restored: number;
  thumbs_generated: number;
  current_file: string | null;
  warnings: string[];
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export type PreviewQueueState =
  | "idle"
  | "running"
  | "paused"
  | "cancelled"
  | "completed"
  | "binary_missing";

export interface PreviewStartPayload {
  video_ids?: number[];
  force?: boolean;
}

export interface PreviewQueueStatus {
  library_id: number;
  state: PreviewQueueState;
  queued: number;
  active: number;
  completed: number;
  skipped: number;
  failed: number;
  total_videos: number;
  ready_videos: number;
  current_video_id: number | null;
  current_file: string | null;
  binary_missing: boolean;
  error: string | null;
  warnings: string[];
  started_at: string | null;
  finished_at: string | null;
}

export type TaxonomyKind = "tags" | "people" | "channels" | "categories";

export interface TaxonomyRef {
  id: number;
  name: string;
}

export interface TaxonomyItem {
  id: number;
  library_id: number;
  name: string;
  video_count: number;
  created_at: string;
}

export interface LibraryTaxonomy {
  tags: TaxonomyItem[];
  people: TaxonomyItem[];
  channels: TaxonomyItem[];
  categories: TaxonomyItem[];
}

export interface PruneUnusedTaxonomyResponse {
  deleted_counts: {
    tags: number;
    people: number;
    channels: number;
    categories: number;
  };
  total_deleted: number;
}

export type WatchStatus = "unwatched" | "in_progress" | "watched";
export type WatchStatusFilter = "all" | WatchStatus;
export type MatchMode = "and" | "or";
export type SortMode =
  | "recently_added"
  | "file_modified"
  | "duration"
  | "last_watched"
  | "title"
  | "random";

export interface VideoFilterState {
  q: string;
  tagIds: number[];
  personIds: number[];
  matchMode: MatchMode;
  channelId: number | null;
  categoryIds: number[];
  watchStatus: WatchStatusFilter;
  sort: SortMode;
  randomSeed: number | null;
}

export interface VideoUpdatePayload {
  title?: string;
  channel_id?: number | null;
  category_ids?: number[];
  tag_ids?: number[];
  person_ids?: number[];
  watch_status?: WatchStatus;
  sort_order?: number | null;
}

export interface VideoOrderItemPayload {
  video_id: number;
  sort_order: number | null;
}

export interface ReorderVideosPayload {
  ordered_video_ids?: number[];
  items?: VideoOrderItemPayload[];
  reset_video_ids?: number[];
}

export interface ReorderVideosResponse {
  updated_count: number;
  videos: VideoItem[];
}

export type BulkEditMode = "add" | "remove" | "replace";

export interface BulkTaxonomyOpPayload {
  mode: BulkEditMode;
  ids: number[];
}

export interface BulkUpdateVideosPayload {
  video_ids: number[];
  tags?: BulkTaxonomyOpPayload;
  people?: BulkTaxonomyOpPayload;
  categories?: BulkTaxonomyOpPayload;
  channel_id?: number | null;
  watch_status?: WatchStatus;
}

export interface BulkUpdateVideosResponse {
  updated_count: number;
  videos: VideoItem[];
}

export interface ThumbnailCandidate {
  index: number;
  timestamp: number;
  url: string;
}

export interface ThumbnailCandidatesResponse {
  video_id: number;
  candidates: ThumbnailCandidate[];
}

export interface VideoItem {
  id: number;
  library_id: number;
  folder_id: number | null;
  file_path: string;
  filename: string;
  title: string;
  file_size: number;
  mtime: number;
  duration: number | null;
  width: number | null;
  height: number | null;
  video_codec: string | null;
  audio_codec: string | null;
  channel_id: number | null;
  channel_name: string | null;
  categories: TaxonomyRef[];
  tags: TaxonomyRef[];
  people: TaxonomyRef[];
  thumb_url: string | null;
  preview_url: string | null;
  preview_status: string;
  sort_order: number | null;
  resume_position: number;
  watch_count: number;
  watch_status: WatchStatus;
  last_watched_at: string | null;
  is_missing: boolean;
  added_at: string;
  updated_at: string;
}

export interface PlaybackSession {
  session_id: string;
  library_id: number;
  video_id: number;
  history_id: number;
  pipe_name: string;
  pid: number | null;
  start_position: number;
  current_position: number;
  duration: number | null;
  watch_status: WatchStatus;
  active: boolean;
  started_at: string;
}

export interface PlayVideoPayload {
  from_start?: boolean;
}

export interface PlayVideoResponse {
  session: PlaybackSession;
  video: VideoItem;
}

export interface ViewHistoryEntry {
  id: number;
  library_id: number;
  video_id: number;
  video_title: string;
  video_filename: string;
  thumb_url: string | null;
  video_duration: number | null;
  video_watch_status: WatchStatus;
  video_resume_position: number;
  video_is_missing: boolean;
  started_at: string;
  ended_at: string | null;
  position_seconds: number;
  duration_seconds: number | null;
}

export interface ClearHistoryResponse {
  deleted_count: number;
}

export type DefaultClickAction = "from_start" | "resume";
export type HardwareAccelMode = "auto" | "cpu";
export type PreviewQuality = "standard" | "high" | "ultra";
export type LibraryCardSize = "sm" | "md" | "lg";

export interface EncoderStatus {
  available: boolean;
  codec: string | null;
  label: string;
  is_hardware: boolean;
  hwaccel: string | null;
  mode: HardwareAccelMode;
  active_codec: string | null;
  active_label: string;
}

export interface OrphanedCacheStats {
  orphan_file_count: number;
  orphan_library_dir_count: number;
  reclaimable_bytes: number;
  skipped_active_libraries: number[];
}

export interface OrphanedCacheCleanupResponse {
  deleted_file_count: number;
  deleted_dir_count: number;
  freed_bytes: number;
  skipped_locked_count: number;
  skipped_active_libraries: number[];
}

export interface AppSettings {
  "appearance.theme": "dark" | "light";
  "appearance.font_scale": number;
  "appearance.grid_columns": number;
  "appearance.sidebar_collapsed": boolean;
  "appearance.reduce_motion": boolean;
  "appearance.library_card_size": LibraryCardSize;
  "app.remember_window_size": boolean;
  "app.window_width": number;
  "app.window_height": number;
  "app.start_on_login": boolean;
  "app.close_to_tray": boolean;
  "playback.default_click_action": DefaultClickAction;
  "player.remember_window_size": boolean;
  "player.window_width": number;
  "player.window_height": number;
  "player.double_click_pause": boolean;
  "media.previews_enabled": boolean;
  "media.hardware_accel": HardwareAccelMode;
  "media.preview_quality": PreviewQuality;
}

export interface WindowBoundsResponse {
  saved: boolean;
  settings: AppSettings;
}

export interface SettingsResponse {
  settings: AppSettings;
  defaults: AppSettings;
}

export interface PickFolderResponse {
  path: string | null;
  cancelled: boolean;
}

export interface PurgeMissingResponse {
  removed_count: number;
  removed_ids: number[];
}

export interface FolderBreadcrumb {
  name: string;
  raw_name: string;
  relative_path: string;
  root_folder_id: number | null;
}

export interface BrowseFolderItem {
  library_id: number;
  root_folder_id: number;
  relative_path: string;
  raw_name: string;
  display_name: string;
  sort_order: number | null;
  node_type: string;
  extra_json: unknown | null;
  video_count: number;
  watched_count: number;
  missing_count: number;
  pinned_cover_video_id: number | null;
  cover_video_id: number | null;
  thumbnail_url: string | null;
  preview_url: string | null;
  preview_version: number | null;
}

export interface BrowseLibraryResponse {
  library_id: number;
  root_folder_id: number | null;
  path: string;
  breadcrumbs: FolderBreadcrumb[];
  folders: BrowseFolderItem[];
  videos: VideoItem[];
}

export interface FolderMetadata {
  library_id: number;
  root_folder_id: number;
  relative_path: string;
  display_name: string | null;
  sort_order: number | null;
  cover_video_id: number | null;
  node_type: string;
  extra_json: unknown | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface FolderMetadataPatchPayload {
  root_folder_id: number;
  relative_path: string;
  display_name?: string | null;
  sort_order?: number | null;
  cover_video_id?: number | null;
  node_type?: string | null;
  extra_json?: unknown | null;
}

export interface FolderOrderItemPayload {
  relative_path: string;
  sort_order: number | null;
}

export interface ReorderFoldersPayload {
  root_folder_id: number;
  ordered_paths?: string[];
  items?: FolderOrderItemPayload[];
  reset?: boolean;
  parent_path?: string;
}

export interface ReorderFoldersResponse {
  updated_count: number;
  folders: FolderMetadata[];
}

export interface SiblingOrderControls {
  index: number;
  total: number;
  sortOrder: number | null;
  hasAnyManualOrder: boolean;
  onMoveUp: () => void | Promise<void>;
  onMoveDown: () => void | Promise<void>;
  onSetPosition: (position: number) => void | Promise<void>;
  onResetAuto: () => void | Promise<void>;
  onResetAllAuto: () => void | Promise<void>;
}
