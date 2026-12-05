"use client";

import { useMemo, useRef, useState } from "react";

import { useLanguage } from "@/components/language-provider";
import { useIncidentList } from "@/hooks/use-incidents";
import {
  IncidentServiceError,
  updateIncidentStatus,
} from "@/services/incidents";
import {
  getIncidentOptionLabel,
  INCIDENT_BRANCHES,
  INCIDENT_CATEGORIES,
  INCIDENT_ORIGINS,
  INCIDENT_STATUSES,
  INCIDENT_STATUS_TRANSITIONS,
  type Incident,
  type IncidentBranch,
  type IncidentOrigin,
  type IncidentStatus,
} from "@/types/incident";

function displayDate(value: string, locale: string): string {
  const date = new Date(value ?? "");
  if (Number.isNaN(date.getTime())) return "Fecha no disponible";
  return new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeStyle: "short" }).format(date);
}

function StatusAction({
  incident,
  disabled,
  onChange,
}: {
  incident: Incident;
  disabled: boolean;
  onChange: (status: IncidentStatus) => void;
}) {
  const { t, localize } = useLanguage();
  const [selected, setSelected] = useState("");
  const options = INCIDENT_STATUS_TRANSITIONS[incident.status] ?? [];

  if (options.length === 0) {
    return <p className="text-sm text-gray-600">{t.incidents.list.finalStatus}</p>;
  }

  return (
    <label className="grid min-w-0 gap-2 font-semibold" htmlFor={`incident-status-${incident.id}`}>
      {t.incidents.list.changeStatus}
      <select
        id={`incident-status-${incident.id}`}
        value={selected}
        disabled={disabled}
        onChange={(event) => {
          const next = options.find((value) => value === event.target.value);
          setSelected("");
          if (next) onChange(next);
        }}
        className="min-h-11 w-full rounded-lg border border-gray-400 bg-white px-3 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-orange-700 disabled:opacity-60"
      >
        <option value="">{t.incidents.list.selectAction}</option>
        {options.map((status) => (
          <option key={status} value={status}>
            {localize(getIncidentOptionLabel(INCIDENT_STATUSES, status))}
          </option>
        ))}
      </select>
    </label>
  );
}

function IncidentCardSkeleton() {
  return (
    <li aria-hidden="true" className="min-w-0">
      <article className="grid min-w-0 gap-4 rounded-xl border border-gray-200 p-4 sm:p-5">
        <header className="flex min-w-0 flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <div className="h-7 w-2/3 rounded bg-gray-200" />
            <div className="mt-2 h-6 w-full rounded bg-gray-200" />
          </div>
          <span className="h-8 w-24 shrink-0 rounded-full bg-gray-200" />
        </header>
        <dl className="grid min-w-0 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {Array.from({ length: 4 }, (_, index) => (
            <div key={index} className="min-w-0">
              <dt className="h-5 w-2/3 rounded bg-gray-200" />
              <dd className="h-6 w-3/4 rounded bg-gray-200" />
            </div>
          ))}
        </dl>
        <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(14rem,0.7fr)] sm:items-end">
          <div className="grid min-w-0 gap-2">
            <span className="h-6 w-1/3 rounded bg-gray-200" />
            <span className="h-11 w-full rounded-lg bg-gray-200" />
          </div>
        </div>
      </article>
    </li>
  );
}

export default function IncidentList() {
  const { t, localize, locale } = useLanguage();
  const m = t.incidents.list;
  const dateLocale = locale("es-CO");
  const [status, setStatus] = useState<IncidentStatus | "">("");
  const [origin, setOrigin] = useState<IncidentOrigin | "">("");
  const [branch, setBranch] = useState<IncidentBranch | "">("");
  const [pendingIds, setPendingIds] = useState<Set<number>>(() => new Set());
  const [rowErrors, setRowErrors] = useState<Record<number, string>>({});
  const pendingRef = useRef(new Set<number>());
  const filters = {
    ...(status ? { status } : {}),
    ...(origin ? { origin } : {}),
    ...(branch ? { branch } : {}),
  };
  const { incidents, loading, error, retry, replaceIncident } = useIncidentList(filters);
  const hasFilters = Boolean(status || origin || branch);
  const preparedIncidents = useMemo(
    () => incidents.map((incident) => ({
      incident,
      formattedDate: displayDate(incident.created_at, dateLocale),
    })),
    [incidents, dateLocale],
  );

  async function changeStatus(incident: Incident, nextStatus: IncidentStatus) {
    if (pendingRef.current.has(incident.id)) return;
    pendingRef.current.add(incident.id);
    setPendingIds((current) => new Set(current).add(incident.id));
    setRowErrors((current) => {
      const next = { ...current };
      delete next[incident.id];
      return next;
    });

    replaceIncident({ ...incident, status: nextStatus });
    try {
      replaceIncident(await updateIncidentStatus(incident.id, nextStatus));
    } catch (caught) {
      replaceIncident(incident);
      const message = caught instanceof IncidentServiceError
        ? caught.fieldErrors.status ?? caught.message
        : "No se pudo cambiar el estado. Inténtalo de nuevo.";
      setRowErrors((current) => ({ ...current, [incident.id]: message }));
    } finally {
      pendingRef.current.delete(incident.id);
      setPendingIds((current) => {
        const next = new Set(current);
        next.delete(incident.id);
        return next;
      });
    }
  }

  return (
    <section className="grid min-w-0 gap-4" aria-labelledby="incident-list-title">
      <div className="grid gap-4 rounded-2xl border border-gray-200 bg-white p-5 sm:grid-cols-3 sm:p-6">
        <label className="grid gap-2 font-semibold" htmlFor="filter-incident-status">
          {t.incidents.status}
          <select
            id="filter-incident-status"
            value={status}
            onChange={(event) => setStatus(
              INCIDENT_STATUSES.find((option) => option.value === event.target.value)?.value ?? "",
            )}
            className="min-h-11 w-full rounded-lg border border-gray-400 bg-white px-3 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-orange-700"
          >
            <option value="">{m.allStatuses}</option>
            {INCIDENT_STATUSES.map(({ value, label }) => (
              <option key={value} value={value}>{localize(label)}</option>
            ))}
          </select>
        </label>
        <label className="grid gap-2 font-semibold" htmlFor="filter-incident-origin">
          {t.incidents.origin}
          <select
            id="filter-incident-origin"
            value={origin}
            onChange={(event) => setOrigin(
              INCIDENT_ORIGINS.find((option) => option.value === event.target.value)?.value ?? "",
            )}
            className="min-h-11 w-full rounded-lg border border-gray-400 bg-white px-3 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-orange-700"
          >
            <option value="">{m.allOrigins}</option>
            {INCIDENT_ORIGINS.map(({ value, label }) => (
              <option key={value} value={value}>{localize(label)}</option>
            ))}
          </select>
        </label>
        <label className="grid gap-2 font-semibold" htmlFor="filter-incident-branch">
          {t.incidents.branch}
          <select
            id="filter-incident-branch"
            value={branch}
            onChange={(event) => setBranch(
              INCIDENT_BRANCHES.find((option) => option.value === event.target.value)?.value ?? "",
            )}
            className="min-h-11 w-full rounded-lg border border-gray-400 bg-white px-3 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-orange-700"
          >
            <option value="">{m.allBranches}</option>
            {INCIDENT_BRANCHES.map(({ value, label }) => (
              <option key={value} value={value}>{localize(label)}</option>
            ))}
          </select>
        </label>
      </div>

      <section
        className="min-w-0 rounded-2xl border border-gray-200 bg-white p-5 sm:p-6"
        aria-labelledby="incident-list-title"
        aria-busy={loading}
      >
        <div className="mb-4 flex flex-wrap items-baseline justify-between gap-2">
          <h2 id="incident-list-title" className="text-xl font-bold">
            {m.title}
          </h2>
          <p role="status" className="text-sm text-gray-600">
            {loading
              ? m.loading
              : error
                ? m.loadFailed
                : m.count(incidents.length)}
          </p>
        </div>

        {loading && (
          <ul aria-hidden="true" className="grid min-w-0 gap-4">
            {Array.from({ length: 3 }, (_, index) => (
              <IncidentCardSkeleton key={index} />
            ))}
          </ul>
        )}
        {!loading && error && (
          <div role="alert" className="rounded-lg border border-red-300 bg-red-50 p-4 text-red-900">
            <p>{localize(error)}</p>
            <button
              type="button"
              onClick={retry}
              className="mt-3 min-h-11 rounded-lg border border-red-700 px-4 font-semibold underline focus-visible:outline-2 focus-visible:outline-offset-2"
            >
              {t.incidents.retry}
            </button>
          </div>
        )}
        {!loading && !error && incidents.length === 0 && (
          <p className="rounded-lg bg-gray-50 p-4 text-gray-700">
            {hasFilters
              ? m.noMatches
              : m.empty}
          </p>
        )}

        {!loading && !error && incidents.length > 0 && (
          <ul className="grid min-w-0 gap-4">
            {preparedIncidents.map(({ incident, formattedDate }) => (
              <li key={incident.id} className="min-w-0">
                <article className="grid min-w-0 gap-4 rounded-xl border border-gray-200 p-4 sm:p-5">
                  <header className="flex min-w-0 flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0">
                      <h3 className="break-words text-lg font-bold">{incident.title ?? m.titleUnavailable}</h3>
                      <p className="mt-2 break-words text-gray-700">{incident.description ?? m.descriptionUnavailable}</p>
                    </div>
                    <span className="inline-flex min-h-8 shrink-0 items-center rounded-full bg-orange-100 px-3 py-1 text-sm font-semibold text-orange-950">
                      {localize(getIncidentOptionLabel(INCIDENT_STATUSES, incident.status))}
                    </span>
                  </header>

                  <dl className="grid min-w-0 gap-3 sm:grid-cols-2 lg:grid-cols-4">
                    <div className="min-w-0">
                      <dt className="text-sm font-semibold text-gray-600">{t.incidents.category}</dt>
                      <dd className="break-words">{localize(getIncidentOptionLabel(INCIDENT_CATEGORIES, incident.category))}</dd>
                    </div>
                    <div className="min-w-0">
                      <dt className="text-sm font-semibold text-gray-600">{t.incidents.origin}</dt>
                      <dd>{localize(getIncidentOptionLabel(INCIDENT_ORIGINS, incident.origin))}</dd>
                    </div>
                    <div className="min-w-0">
                      <dt className="text-sm font-semibold text-gray-600">{t.incidents.branch}</dt>
                      <dd className="break-words">{localize(getIncidentOptionLabel(INCIDENT_BRANCHES, incident.branch))}</dd>
                    </div>
                    <div className="min-w-0">
                      <dt className="text-sm font-semibold text-gray-600">{m.createdAt}</dt>
                      <dd>{localize(formattedDate)}</dd>
                    </div>
                  </dl>

                  <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(14rem,0.7fr)] sm:items-end">
                    <StatusAction
                      incident={incident}
                      disabled={pendingIds.has(incident.id)}
                      onChange={(nextStatus) => void changeStatus(incident, nextStatus)}
                    />
                    {pendingIds.has(incident.id) && (
                      <p role="status" className="text-sm text-gray-700">
                        {m.updatingStatus}
                      </p>
                    )}
                  </div>
                  {rowErrors[incident.id] && (
                    <p role="alert" className="rounded-lg border border-red-300 bg-red-50 p-3 text-red-900">
                      {localize(rowErrors[incident.id])}
                    </p>
                  )}
                </article>
              </li>
            ))}
          </ul>
        )}
      </section>
    </section>
  );
}
