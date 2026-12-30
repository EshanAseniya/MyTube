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
