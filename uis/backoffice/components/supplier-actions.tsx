"use client";

import dynamic from "next/dynamic";
import { useState } from "react";

import { useLanguage } from "@/components/language-provider";
import { track } from "@/services/telemetry";
import { updateSupplierRate, updateSupplierStatus } from "@/services/suppliers";
import { SupplierStatus, type Supplier } from "@/types/supplier";

function SupplierRateEditorLoading() {
  const { t } = useLanguage();
  return (
    <div className="grid min-h-[11.25rem] min-w-48 content-start gap-2" role="status" aria-busy="true">
      <span className="sr-only">{t.suppliers.actions.loadingEditor}</span>
    </div>
  );
}

const SupplierRateEditor = dynamic(() => import("@/components/supplier-rate-editor"), {
  loading: SupplierRateEditorLoading,
});

export default function SupplierActions({ supplier, onSaved }: {
  supplier: Supplier;
  onSaved: (supplier: Supplier) => void;
}) {
  const { t, localize } = useLanguage();
  const m = t.suppliers.actions;
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const buttonClass = "min-h-11 rounded-lg border border-gray-400 px-3 text-sm font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 disabled:opacity-60";

  async function save(
    operation: () => Promise<Supplier>,
    message: string,
    onSuccess?: (updated: Supplier) => void,
  ) {
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      const updated = await operation();
      onSaved(updated);
      onSuccess?.(updated);
      setEditing(false);
      setSuccess(message);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "No se pudo actualizar el proveedor.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid min-w-48 gap-2">
      {editing ? (
        <SupplierRateEditor
          supplier={supplier}
          busy={busy}
          error={error}
          buttonClass={buttonClass}
          onCancel={() => { setEditing(false); setError(null); }}
          onInvalid={() => {
            setSuccess(null);
            setError("La tarifa debe ser un número mayor que cero.");
          }}
          onSubmit={(rate) => void save(
            () => updateSupplierRate(supplier.id, rate),
            "Tarifa actualizada.",
            () => track("supplier_rate_changed", {
              supplier_id: supplier.id,
              country: supplier.country === "Colombia" ? "CO" : "US",
              currency: supplier.currency,
              new_rate: rate,
            }),
          )}
        />
      ) : (
        <button type="button" disabled={busy} className={buttonClass}
          aria-label={m.editRateAria(supplier.name)}
          onClick={() => { setEditing(true); setError(null); setSuccess(null); }}>
          {m.editRate}
        </button>
      )}
      <button type="button" disabled={busy} className={buttonClass}
        aria-label={supplier.status === SupplierStatus.Active ? m.suspendAria(supplier.name) : m.activateAria(supplier.name)}
        onClick={() => {
          // Irreversible action (BRIEFING NIST §5): explicit human confirmation naming the supplier.
          const suspending = supplier.status === SupplierStatus.Active;
          const question = suspending
            ? m.confirmSuspend(supplier.name)
            : m.confirmActivate(supplier.name);
          if (!window.confirm(question)) {
            setError(null);
            setSuccess("Cambio cancelado: el proveedor no se ha modificado.");
            return;
          }
          void save(
            () => updateSupplierStatus(supplier.id, suspending ? SupplierStatus.Suspended : SupplierStatus.Active, { confirmed: true }),
            suspending ? "Proveedor suspendido." : "Proveedor activado.",
          );
        }}>
        {supplier.status === SupplierStatus.Active ? m.suspend : m.activate}
      </button>
      {busy && <p role="status">{m.saving}</p>}
      {error && <p id={`supplier-action-error-${supplier.id}`} role="alert" className="text-sm text-red-800">{localize(error)}</p>}
      {success && <p role="status" className="text-sm text-green-900">{localize(success)}</p>}
    </div>
  );
}
