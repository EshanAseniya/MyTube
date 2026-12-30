export interface BinaryStatus {
  name: string;
  available: boolean;
  path: string | null;
  expected_path: string;
  download_hint: string;
}

export interface HealthResponse {
  app_name: string;
  status: "ok";
  binaries: Record<string, BinaryStatus>;
}

export interface LibraryFolder {
  id: number;
  library_id: number;
  path: string;
  created_at: string;
}

export interface Library {
  id: number;
  name: string;
  auto_seed_channel: boolean;
  auto_seed_category: boolean;
  folders: LibraryFolder[];
  video_count: number;
  created_at: string;
  updated_at: string;
}

export interface LibraryCreatePayload {
  name: string;
  folders: string[];
  auto_seed_channel: boolean;
  auto_seed_category: boolean;
}

export interface LibraryUpdatePayload {
  name?: string;
  folders?: string[];
  auto_seed_channel?: boolean;
  auto_seed_category?: boolean;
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
  video_codec: string | NoneOrString;
  audio_codec: string | NoneOrString;
  channel_id: number | null;
  channel_name: string | null;
  category_id: number | null;
  category_name: string | null;
  thumb_url: string | null;
  preview_url: string | null;
  preview_status: string;
  resume_position: number;
  watch_count: number;
  watch_status: "unwatched" | "in_progress" | "watched";
  last_watched_at: string | null;
  is_missing: boolean;
  added_at: string;
  updated_at: string;
}

type NoneOrString = string | null;
