import { useEffect, useState } from "react";
import {
  extractThumbnailCandidates,
  selectThumbnailCandidate,
} from "../api/videos";
import type { ThumbnailCandidate, VideoItem } from "../types/models";
import "./ThumbnailPicker.css";

interface ThumbnailPickerProps {
  libraryId: number;
  video: VideoItem;
  onThumbnailUpdated: (updated: VideoItem) => void;
}

function formatTimestamp(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  const mins = Math.floor(total / 60);
  const secs = total % 60;
  return `${mins}:${String(secs).padStart(2, "0")}`;
}

export function ThumbnailPicker({
  libraryId,
  video,
  onThumbnailUpdated,
}: ThumbnailPickerProps) {
  const [candidates, setCandidates] = useState<ThumbnailCandidate[]>([]);
  const [loadingMode, setLoadingMode] = useState<"even" | "random" | null>(null);
  const [selectingIndex, setSelectingIndex] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);

  useEffect(() => {
    setCandidates([]);
    setSelectedIndex(null);
    setError(null);
    setLoadingMode(null);
  }, [video.id]);

  async function handleExtract(randomize: boolean) {
    setLoadingMode(randomize ? "random" : "even");
    setError(null);
    setSelectedIndex(null);
    try {
      const resp = await extractThumbnailCandidates(libraryId, video.id, {
        randomize,
      });
      setCandidates(resp.candidates);
    } catch (err: unknown) {
      setError(
        err instanceof Error ? err.message : "Failed to extract candidate frames"
      );
    } finally {
      setLoadingMode(null);
    }
  }

  async function handleSelect(index: number) {
    setSelectingIndex(index);
    setError(null);
    try {
      const updated = await selectThumbnailCandidate(libraryId, video.id, index);
      setSelectedIndex(index);
      onThumbnailUpdated(updated);
    } catch (err: unknown) {
      setError(
        err instanceof Error ? err.message : "Failed to update thumbnail"
      );
    } finally {
      setSelectingIndex(null);
    }
  }

  return (
    <div className="thumb-picker">
      <div className="thumb-picker__header">
        <span className="thumb-picker__title">Thumbnail Picker</span>
        <div className="thumb-picker__actions">
          <button
            type="button"
            className="btn btn--secondary btn--sm"
            onClick={() => void handleExtract(false)}
            disabled={loadingMode !== null || video.is_missing}
          >
            {loadingMode === "even" ? "Extracting..." : "Extract 5 Frames"}
          </button>
          {candidates.length > 0 && (
            <button
              type="button"
              className="btn btn--secondary btn--sm"
              onClick={() => void handleExtract(true)}
              disabled={loadingMode !== null || video.is_missing}
              title="Extract 5 random frames across the video"
            >
              {loadingMode === "random" ? "Randomizing..." : "Randomize"}
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="thumb-picker__error" role="alert">
          {error}
        </div>
      )}

      {candidates.length > 0 && (
        <div className="thumb-picker__grid">
          {candidates.map((frame) => {
            const isSelected = selectedIndex === frame.index;
            const isBusy = selectingIndex === frame.index;
            return (
              <button
                key={frame.index}
                type="button"
                className={`thumb-picker__frame${isSelected ? " thumb-picker__frame--selected" : ""}`}
                onClick={() => void handleSelect(frame.index)}
                disabled={selectingIndex !== null}
                title={`Use frame at ${formatTimestamp(frame.timestamp)}`}
              >
                <img
                  src={frame.url}
                  alt={`Candidate frame ${frame.index + 1}`}
                  className="thumb-picker__img"
                />
                <span className="thumb-picker__ts">
                  {isBusy ? "Saving..." : formatTimestamp(frame.timestamp)}
                </span>
              </button>
            );
          })}
        </div>
      )}

      {loadingMode === null && candidates.length === 0 && !error && (
        <p className="thumb-picker__hint">
          Extract 5 evenly-spaced frames from this video to pick a custom thumbnail.
        </p>
      )}
    </div>
  );
}
