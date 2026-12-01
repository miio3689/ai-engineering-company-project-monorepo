"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { type LiveState, connectRealtimeEvents, mergeCreatedTicket } from "@/services/realtime-events";
import { generateRfpProposal, getRfpTicket, listRfpTickets, submitRfpDecision, uploadRfp } from "@/services/rfp";
import type { RfpDecision, RfpTicketCreated, RfpTicketDetail, RfpTicketSummary } from "@/types/rfp";

const POLL_MS = 3000;

/** The worker is (or may still be, after an error it retries) working on the ticket. */
function stillWorking(ticket: Pick<RfpTicketSummary, "status" | "stage">): boolean {
  return ticket.status === "analizando"
    || ticket.status === "generando_borrador"
    || (ticket.status === "en_evaluación" && ticket.stage !== "listo_para_aprobacion")
    // Part 3: branches resume in the worker after each decision.
    || ticket.status === "esperando_aprobación";
}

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

  // Real-time: new RFP tickets are pushed by the server (SSE), no reload and no refetch per event.
  const [live, setLive] = useState<LiveState>({ state: "connecting" });
  const [arrivals, setArrivals] = useState<RfpTicketCreated[]>([]);
  const announced = useRef(new Set<string>());
  useEffect(() => {
    const connection = connectRealtimeEvents({
      onTicketCreated(created) {
        setTickets((previous) => mergeCreatedTicket(previous, created)); // dedupe by ticket_id
        if (!announced.current.has(created.ticket_id)) {
          announced.current.add(created.ticket_id);
          setArrivals((previous) => [created, ...previous].slice(0, 5));
        }
      },
      // Away longer than the server replay window: one refetch of the list, then SSE again.
      onResync() {
        void refreshList();
      },
      onState: setLive,
    });
    return () => connection.close();
  }, [refreshList]);

  const dismissArrival = useCallback((ticketId: string) => {
    setArrivals((previous) => previous.filter((arrival) => arrival.ticket_id !== ticketId));
  }, []);

  const select = useCallback((ticketId: string) => {
    selectedRef.current = ticketId;
    setSelectedId(ticketId);
    setDetail(null);
    setDetailError(null);
    void refreshDetail(ticketId);
  }, [refreshDetail]);

  // Poll while something is being analysed (also after an error: the worker retries it).
  const anyInProgress = tickets.some(stillWorking) || (detail !== null && stillWorking(detail));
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

  const [proposalError, setProposalError] = useState<string | null>(null);
  const generateProposal = useCallback(async (ticketId: string) => {
    setProposalError(null);
    try {
      await generateRfpProposal(ticketId);
      await refreshList();
      if (selectedRef.current === ticketId) await refreshDetail(ticketId);
    } catch (caught: unknown) {
      setProposalError(caught instanceof Error ? caught.message : "No se pudo iniciar la redacción.");
    }
  }, [refreshList, refreshDetail]);

  const [decisionError, setDecisionError] = useState<string | null>(null);
  const decide = useCallback(async (
    ticketId: string,
    departmentId: string,
    body: { decision: RfpDecision; approver: string; comments?: string },
  ) => {
    setDecisionError(null);
    try {
      await submitRfpDecision(ticketId, departmentId, body);
      await refreshDetail(ticketId);
      return true;
    } catch (caught: unknown) {
      setDecisionError(caught instanceof Error ? caught.message : "No se pudo registrar la decisión.");
      return false;
    }
  }, [refreshDetail]);

  return {
    tickets,
    live,
    arrivals,
    dismissArrival,
    decide,
    decisionError,
    proposalError,
    generateProposal,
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
