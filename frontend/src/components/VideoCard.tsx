import { useEffect, useState } from "react";
import type { VideoItem } from "../types/models";
import "./VideoCard.css";

interface VideoCardProps {
  video: VideoItem;
}

function formatDuration(seconds: number | null): string | null {
  if (seconds === null || !Number.isFinite(seconds) || seconds < 0) {
    return null;
  }
  const total = Math.floor(seconds);
  const hours = Math.floor(total / 3600);
  const mins = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  if (hours > 0) {
    return `${hours}:${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  }
  return `${mins}:${String(secs).padStart(2, "0")}`;
}

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(1)} KB`;
  const mb = kb / 1024;
  if (mb < 1024) return `${mb.toFixed(1)} MB`;
  return `${(mb / 1024).toFixed(2)} GB`;
}

function getExtension(filename: string): string {
  const idx = filename.lastIndexOf(".");
  return idx >= 0 ? filename.slice(idx + 1).toUpperCase() : "VIDEO";
}

export function VideoCard({ video }: VideoCardProps) {
  const [thumbFailed, setThumbFailed] = useState(false);

  useEffect(() => {
    setThumbFailed(false);
  }, [video.thumb_url]);

  const durationLabel = formatDuration(video.duration);
  const resolutionLabel =
    video.width && video.height ? `${video.width}x${video.height}` : null;

  return (
    <article
      className={`video-card${video.is_missing ? " video-card--missing" : ""}`}
      title={video.file_path}
    >
      <div className="video-card__media">
        {video.thumb_url && !thumbFailed ? (
          <img
            src={video.thumb_url}
            alt={video.title}
            className="video-card__thumb"
            loading="lazy"
            onError={() => setThumbFailed(true)}
          />
        ) : (
          <div className="video-card__placeholder">
            {getExtension(video.filename)}
          </div>
        )}
        {video.is_missing && (
          <span className="video-card__badge video-card__badge--missing">
            Missing
          </span>
        )}
        {durationLabel && (
          <span className="video-card__badge">{durationLabel}</span>
        )}
      </div>

      <div className="video-card__body">
        <h3 className="video-card__title">{video.title}</h3>
        <div className="video-card__meta">
          {resolutionLabel && <span>{resolutionLabel}</span>}
          {video.video_codec && <span>{video.video_codec.toUpperCase()}</span>}
          <span>{formatFileSize(video.file_size)}</span>
        </div>
        {(video.channel_name || video.category_name) && (
          <div className="video-card__pills">
            {video.channel_name && (
              <span className="video-card__pill">{video.channel_name}</span>
            )}
            {video.category_name && (
              <span className="video-card__pill">{video.category_name}</span>
            )}
          </div>
        )}
      </div>
    </article>
  );
}
