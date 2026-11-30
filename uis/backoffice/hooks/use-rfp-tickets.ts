"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { getRfpTicket, listRfpTickets, uploadRfp } from "@/services/rfp";
import type { RfpTicketDetail, RfpTicketSummary } from "@/types/rfp";

const POLL_MS = 3000;

/**
 * Lista de tickets RFP + ticket seleccionado. Mientras algún ticket esté en
 * "analizando" consulta el estado cada 3 s (el análisis corre en el worker).
 */
export function useRfpTickets() {
  const [tickets, setTickets] = useState<RfpTicketSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<RfpTicketDetail | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const selectedRef = useRef<string | null>(null);

  const refreshList = useCallback(async (signal?: AbortSignal) => {
    try {
      const next = await listRfpTickets(signal);
      if (signal?.aborted) return;
      setTickets(next);
      setListError(null);
    } catch (caught: unknown) {
      if (signal?.aborted) return;
      setListError(caught instanceof Error ? caught.message : "No se pudieron cargar los tickets.");
    } finally {
      if (!signal?.aborted) setLoaded(true);
    }
  }, []);

  const refreshDetail = useCallback(async (ticketId: string, signal?: AbortSignal) => {
    try {
      const next = await getRfpTicket(ticketId, signal);
      if (signal?.aborted || selectedRef.current !== ticketId) return;
      setDetail(next);
      setDetailError(null);
    } catch (caught: unknown) {
      if (signal?.aborted) return;
      setDetailError(caught instanceof Error ? caught.message : "No se pudo cargar el ticket.");
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    async function loadTickets() {
      try {
        const first = await listRfpTickets(controller.signal);
        if (controller.signal.aborted) return;
        setTickets(first);
        setListError(null);
      } catch (caught: unknown) {
        if (controller.signal.aborted) return;
        setListError(caught instanceof Error ? caught.message : "No se pudieron cargar los tickets.");
      } finally {
        if (!controller.signal.aborted) setLoaded(true);
      }
    }
    void loadTickets();
    return () => controller.abort();
  }, []);

  const select = useCallback((ticketId: string) => {
    selectedRef.current = ticketId;
    setSelectedId(ticketId);
    setDetail(null);
    setDetailError(null);
    void refreshDetail(ticketId);
  }, [refreshDetail]);

  // Poll while something is being analysed (also after an error: the worker retries it).
  const anyInProgress = tickets.some((ticket) => ticket.status === "analizando")
    || (detail !== null && detail.status === "analizando");
  useEffect(() => {
    if (!anyInProgress) return;
    const controller = new AbortController();
    const timer = window.setInterval(() => {
      void refreshList(controller.signal);
      if (selectedRef.current) void refreshDetail(selectedRef.current, controller.signal);
    }, POLL_MS);
    return () => {
      window.clearInterval(timer);
      controller.abort();
    };
  }, [anyInProgress, refreshList, refreshDetail]);

  const upload = useCallback(async (file: File) => {
    setUploading(true);
    setUploadError(null);
    try {
      const accepted = await uploadRfp(file);
      await refreshList();
      select(accepted.ticket_id);
      return true;
    } catch (caught: unknown) {
      setUploadError(caught instanceof Error ? caught.message : "No se pudo subir la RFP.");
      return false;
    } finally {
      setUploading(false);
    }
  }, [refreshList, select]);

  return {
    tickets,
    loaded,
    selectedId,
    detail,
    listError,
    detailError,
    uploadError,
    uploading,
    select,
    upload,
    reload: () => void refreshList(),
  };
}
