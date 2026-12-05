"use client";

import dynamic from "next/dynamic";
import { useRef, useState } from "react";

import { useLanguage } from "@/components/language-provider";
import { useIncidentAnalysis } from "@/hooks/use-incident-analysis";

function AnalysisResultsLoading() {
  const { t } = useLanguage();
  return (
    <div className="incident-results min-h-[32rem]" role="status" aria-busy="true">
      <span className="sr-only">{t.incidents.analysis.preparingResults}</span>
    </div>
  );
}

const AnalysisResults = dynamic(() => import("@/components/incident-analysis-results"), {
  loading: AnalysisResultsLoading,
});

export default function IncidentAnalysisDashboard() {
  const { t, localize } = useLanguage();
  const m = t.incidents.analysis;
  const inputRef = useRef<HTMLInputElement>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [fileName, setFileName] = useState<string | null>(null);
  const { analysis, isAnalyzing, isDownloading, error, analyze, download } = useIncidentAnalysis();

  async function submitFile(file?: File): Promise<void> {
    if (!file) return;
    setFileName(file.name);
    await analyze(file);
  }

  function handleFile(file?: File): void {
    if (!file) return;
    if (!file.name.toLocaleLowerCase().endsWith(".csv")) {
      setFileName(file.name);
      void analyze(file);
      return;
    }
    void submitFile(file);
  }

  return (
    <div className="incident-analysis-page">
      <header className="incident-page-header">
        <div>
          <p className="incident-eyebrow">{m.eyebrow}</p>
          <h1>{m.title}</h1>
          <p>{m.intro}</p>
        </div>
        <span className="incident-header-mark" aria-hidden="true">B</span>
      </header>

      <section className="incident-upload-card" aria-labelledby="incident-upload-title">
        <div>
          <h2 id="incident-upload-title">{m.uploadTitle}</h2>
          <p>{m.uploadIntro}</p>
        </div>
        <button
          type="button"
          className={`incident-dropzone${isDragging ? " is-dragging" : ""}`}
          onClick={() => inputRef.current?.click()}
          onDragOver={(event) => {
            event.preventDefault();
            setIsDragging(true);
          }}
          onDragLeave={() => setIsDragging(false)}
          onDrop={(event) => {
            event.preventDefault();
            setIsDragging(false);
            handleFile(event.dataTransfer.files[0]);
          }}
          disabled={isAnalyzing}
          aria-label={m.dropzoneAria}
        >
          <span className="incident-upload-icon" aria-hidden="true">↑</span>
          <strong>{isDragging ? m.dropHere : m.dragOrSelect}</strong>
          <span>{m.expectedFormat}</span>
          {fileName && <span className="incident-file-name">{m.file(fileName)}</span>}
        </button>
        <input
          ref={inputRef}
          className="incident-file-input"
          type="file"
          accept=".csv,text/csv"
          onChange={(event) => {
            handleFile(event.target.files?.[0]);
            event.currentTarget.value = "";
          }}
          aria-label={m.fileInputAria}
        />
        {isAnalyzing && (
          <p className="incident-loading" role="status">
            <span className="incident-spinner" aria-hidden="true" />
            {m.analyzing}
          </p>
        )}
        {error && (
          <div className="incident-error" role="alert">
            <p>{localize(error)}</p>
            <button
              type="button"
              onClick={() => analysis ? void download() : inputRef.current?.click()}
              disabled={isAnalyzing || isDownloading}
            >
              {analysis ? m.retryDownload : m.selectAnother}
            </button>
          </div>
        )}
      </section>

      {analysis && (
        <>
          <div className="incident-results-heading">
            <div>
              <p className="incident-eyebrow">{m.reportGenerated}</p>
              <h2>{m.summaryTitle}</h2>
            </div>
            <button
              type="button"
              className="incident-export-button"
              onClick={() => void download()}
              disabled={isDownloading}
            >
              {isDownloading ? m.preparingCsv : m.downloadCsv}
            </button>
          </div>
          <AnalysisResults analysis={analysis} />
        </>
      )}
    </div>
  );
}
