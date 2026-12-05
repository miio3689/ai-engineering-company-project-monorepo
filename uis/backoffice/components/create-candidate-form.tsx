"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";

import { useLanguage } from "@/components/language-provider";
import { getStageLabel, getStatusLabel } from "@/lib/candidate-labels";
import { createCandidate } from "@/services/api";
import type { CandidateStage, CandidateStatus } from "@/types/models";
import { validateCandidateForm, type CandidateFormErrors, type CandidateFormValues } from "@/lib/candidate-form-validation";

const STATUS_OPTIONS: CandidateStatus[] = ["received", "in_progress", "selected", "discarded"];
const STAGE_OPTIONS: CandidateStage[] = [
  "pending",
  "review",
  "personal_interview",
  "technical_interview",
  "offer_presented",
];

const INITIAL_VALUES: CandidateFormValues = {
  name: "",
  email: "",
  phone: "",
  position: "",
  linkedinUrl: "",
  resumeUrl: "",
  yearsOfExperience: "0",
  status: "received",
  stage: "pending",
  appliedAt: new Date().toISOString().slice(0, 10),
};

export default function CreateCandidateForm() {
  const router = useRouter();
  const { t, localize } = useLanguage();
  const m = t.candidates.form;
  const [values, setValues] = useState<CandidateFormValues>(INITIAL_VALUES);
  const [errors, setErrors] = useState<CandidateFormErrors>({});
  const [busy, setBusy] = useState(false);
  const [apiError, setApiError] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  const handleChange = <K extends keyof CandidateFormValues>(key: K, value: CandidateFormValues[K]) => {
    setValues((prev) => ({ ...prev, [key]: value }));
    setErrors((prev) => ({ ...prev, [key]: undefined }));
    setApiError(null);
    setSuccessMessage(null);
  };

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();

    const validation = validateCandidateForm(values);
    if (!validation.valid) {
      setErrors(validation.errors);
      setSuccessMessage(null);
      return;
    }

    try {
      setBusy(true);
      setApiError(null);

      await createCandidate({
        name: values.name.trim(),
        email: values.email.trim(),
        phone: values.phone.trim(),
        position: values.position.trim(),
        linkedinUrl: values.linkedinUrl.trim() || undefined,
        resumeUrl: values.resumeUrl.trim() || undefined,
        yearsOfExperience: Number(values.yearsOfExperience),
        status: values.status,
        stage: values.stage,
        appliedAt: values.appliedAt,
      });

      setValues({
        ...INITIAL_VALUES,
        appliedAt: new Date().toISOString().slice(0, 10),
      });
      setErrors({});
      setSuccessMessage("Candidatura creada correctamente.");
      router.refresh();
    } catch (error) {
      setApiError(error instanceof Error ? error.message : "No se pudo crear la candidatura.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="form-panel" aria-label={m.createAria}>
      <h2>{m.newTitle}</h2>
      <form onSubmit={handleSubmit} className="form-grid" noValidate>
        <label>
          {m.fullName}
          <input
            type="text"
            value={values.name}
            onChange={(event) => {
              handleChange("name", event.target.value);
            }}
            aria-invalid={Boolean(errors.name)}
          />
          {errors.name && <span className="field-error">{localize(errors.name)}</span>}
        </label>

        <label>
          {m.email}
          <input
            type="email"
            value={values.email}
            onChange={(event) => {
              handleChange("email", event.target.value);
            }}
            aria-invalid={Boolean(errors.email)}
          />
          {errors.email && <span className="field-error">{localize(errors.email)}</span>}
        </label>

        <label>
          {m.phone}
          <input
            type="tel"
            value={values.phone}
            onChange={(event) => {
              handleChange("phone", event.target.value);
            }}
            aria-invalid={Boolean(errors.phone)}
          />
          {errors.phone && <span className="field-error">{localize(errors.phone)}</span>}
        </label>

        <label>
          {m.position}
          <input
            type="text"
            value={values.position}
            onChange={(event) => {
              handleChange("position", event.target.value);
            }}
            aria-invalid={Boolean(errors.position)}
          />
          {errors.position && <span className="field-error">{localize(errors.position)}</span>}
        </label>

        <label>
          {m.linkedin}
          <input
            type="url"
            value={values.linkedinUrl}
            onChange={(event) => {
              handleChange("linkedinUrl", event.target.value);
            }}
            aria-invalid={Boolean(errors.linkedinUrl)}
          />
          {errors.linkedinUrl && <span className="field-error">{localize(errors.linkedinUrl)}</span>}
        </label>

        <label>
          {m.resumeUrl}
          <input
            type="url"
            value={values.resumeUrl}
            onChange={(event) => {
              handleChange("resumeUrl", event.target.value);
            }}
            aria-invalid={Boolean(errors.resumeUrl)}
          />
          {errors.resumeUrl && <span className="field-error">{localize(errors.resumeUrl)}</span>}
        </label>

        <label>
          {m.years}
          <input
            type="number"
            min={0}
            step={1}
            value={values.yearsOfExperience}
            onChange={(event) => {
              handleChange("yearsOfExperience", event.target.value);
            }}
            aria-invalid={Boolean(errors.yearsOfExperience)}
          />
          {errors.yearsOfExperience && <span className="field-error">{localize(errors.yearsOfExperience)}</span>}
        </label>

        <label>
          {m.appliedAt}
          <input
            type="date"
            value={values.appliedAt}
            onChange={(event) => {
              handleChange("appliedAt", event.target.value);
            }}
            aria-invalid={Boolean(errors.appliedAt)}
          />
          {errors.appliedAt && <span className="field-error">{localize(errors.appliedAt)}</span>}
        </label>

        <label>
          {m.status}
          <select
            value={values.status}
            onChange={(event) => {
              handleChange("status", event.target.value as CandidateStatus);
            }}
          >
            {STATUS_OPTIONS.map((status) => (
              <option key={status} value={status}>
                {localize(getStatusLabel(status))}
              </option>
            ))}
          </select>
          {errors.status && <span className="field-error">{localize(errors.status)}</span>}
        </label>

        <label>
          {m.stage}
          <select
            value={values.stage}
            onChange={(event) => {
              handleChange("stage", event.target.value as CandidateStage);
            }}
          >
            {STAGE_OPTIONS.map((stage) => (
              <option key={stage} value={stage}>
                {localize(getStageLabel(stage))}
              </option>
            ))}
          </select>
          {errors.stage && <span className="field-error">{localize(errors.stage)}</span>}
        </label>

        <div className="form-actions full-row">
          <button type="submit" className="primary-button" disabled={busy}>
            {busy ? m.saving : m.create}
          </button>
        </div>

        {apiError && (
          <p className="feedback-error full-row" role="alert">
            {localize(apiError)}
          </p>
        )}
        {successMessage && (
          <p className="feedback-success full-row" role="status">
            {localize(successMessage)}
          </p>
        )}
      </form>
    </section>
  );
}
