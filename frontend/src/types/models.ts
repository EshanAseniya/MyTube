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
