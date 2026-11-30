"use client";

import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight,
  ChevronRight,
  ChevronsDownUp,
  ChevronsUpDown,
  Download,
  Keyboard,
  LayoutGrid,
  Mail,
  MessageCircle,
  Phone,
  RotateCcw,
  Rows3,
  Search,
  ExternalLink,
  FileText,
  Flame,
  MoreHorizontal,
  PanelLeftClose,
  PanelLeftOpen,
  Play,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sliders,
  Star,
  Trash2,
} from "lucide-react";
import { RequirementGrid } from "@/components/workspace/RequirementGrid";
import { StrategySliders } from "@/components/workspace/StrategySliders";
import { EvidenceGraph } from "@/components/workspace/EvidenceGraph";
import { ActionDraftEditor, type DraftBuffer } from "@/components/workspace/ActionDraftEditor";
import { ResearchUtilities } from "@/components/workspace/ResearchUtilities";
import { ApprovalView } from "@/components/workspace/ApprovalView";
import { EvidenceDialog } from "@/components/workspace/EvidenceDialog";
import { ParetoChart } from "@/components/workspace/ParetoChart";
import { TelemetryPanel } from "@/components/workspace/TelemetryPanel";
import { PlanHistory } from "@/components/workspace/PlanHistory";
import { DecisionChecklist } from "@/components/workspace/DecisionChecklist";
import { PurchasingHandoff } from "@/components/workspace/PurchasingHandoff";
import { ProjectTeam } from "@/components/workspace/ProjectTeam";
import { SourceHistory } from "@/components/workspace/SourceHistory";
import { SortHeader, compareValues, useSort } from "@/components/SortHeader";
import { AuditBadge, MatchStatusBadge, ReadinessBadge, StockBadge, formatAttr, matchMeta } from "@/components/workspace/StatusBadges";
import { MarketBenchmarkButton, ProofPackButton, ResearchDepthToggle, type ProofImage, type ResearchDepth } from "@/components/workspace/UpcomingCapabilities";
import { createClient } from "@/lib/supabase/client";
import {
  API_BASE,
  capturePlanProofPack,
  evidenceCoverage,
  formatINR,
  hasUnknownShipping,
  isRecommendedPlan,
  generateActionDraft,
  getHealth,
  getProject,
  getLatestResearch,
  cancelResearch,
  overrideOfferMatch,
  runOptimise,
  runRescueSimulation,
  startLiveResearch,
  updateRequirements,
  verifySupplierTrust,
  type SupplierTrustReport,
} from "@/lib/api";
import type {
  NormalizedOffer,
  ProductMatchResult,
  ProjectDetail,
  PurchasingPlan,
  RescueResponse,
  RequirementSpec,
  OptimisationWeights,
  FieldEvidence,
  ProjectConstraints,
} from "@/types/procurement";

type TabKey =
  | "review"
  | "research"
  | "compare"
  | "optimise"
  | "audit"
  | "rescue"
  | "actions";

const validTabs: TabKey[] = ["review", "research", "compare", "optimise", "audit", "rescue", "actions"];
function validTab(value: string | null): TabKey | null {
  return validTabs.includes(value as TabKey) ? value as TabKey : null;
}

function ProjectWorkspaceInner() {
  const params = useParams<{ id: string }>();
  const searchParams = useSearchParams();
  const projectId = params.id;

  const initialTab = validTab(searchParams.get("tab")) || "review";
  const [defaultTab, setTabState] = useState<TabKey>(initialTab);
  const tab = validTab(searchParams.get("tab")) ?? defaultTab;
  function setTab(next: TabKey) {
    const url = new URL(window.location.href);
    if (url.searchParams.get("tab") === next) return;
    url.searchParams.set("tab", next);
    window.history.pushState(null, "", url);
  }
  const [project, setProject] = useState<ProjectDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyMsg, setBusyMsg] = useState<string | null>(null);
  const operationLock = useRef(false);
  const priorityTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const priorityPhaseRef = useRef<"debouncing" | "solving" | null>(null);
  const [priorityPhase, setPriorityPhase] = useState<"debouncing" | "solving" | null>(null);
  const [pendingWeights, setPendingWeights] = useState<OptimisationWeights | null>(null);
  const hydrated = useRef(false);
  const inputsDirty = useRef(false);
  const stream = useRef<EventSource | null>(null);
  const [researchRunId, setResearchRunId] = useState<string | null>(null);
  const [researchStartedAt, setResearchStartedAt] = useState<number | null>(null);
  const [cancellingResearch, setCancellingResearch] = useState(false);
  const [showDismissed, setShowDismissed] = useState(false);
  const [trustByDomain, setTrustByDomain] = useState<Record<string, SupplierTrustReport>>({});
  const [trustBusyDomain, setTrustBusyDomain] = useState<string | null>(null);
  const [draftBuffers, setDraftBuffers] = useState<Record<string, DraftBuffer>>({});
  const [draftStorageKey, setDraftStorageKey] = useState<string | null>(null);

  // Live SSE Research
  const [liveEvents, setLiveEvents] = useState<
    Array<{ event: string; data: Record<string, unknown> }>
  >([]);

  // Selected plan & evidence dialog
  const [selectedPlanId, setSelectedPlanId] = useState<string | null>(null);
  const [evidenceModal, setEvidenceModal] = useState<{
    offer: NormalizedOffer;
    match: ProductMatchResult | null;
    field?: FieldEvidence["field_name"];
  } | null>(null);

  // Rescue simulator controls
  const [disabledSuppliers, setDisabledSuppliers] = useState<string[]>([]);
  const [rescueBudgetINR, setRescueBudgetINR] = useState<string>("");
  const [rescueMaxSup, setRescueMaxSup] = useState<string>("");
  const [rescueResult, setRescueResult] = useState<RescueResponse | null>(null);
  const [rescueInputs, setRescueInputs] = useState("");

  // Editable constraints in Review tab
  const [budgetINR, setBudgetINR] = useState<string>("");
  const [maxSuppliers, setMaxSuppliers] = useState<string>("");
  const [claimItc, setClaimItc] = useState(false);
  const [requirementRows, setRequirementRows] = useState<RequirementSpec[]>([]);
  const [constraintEdits, setConstraintEdits] = useState<Partial<ProjectConstraints>>({});
  const [editBaseRevision, setEditBaseRevision] = useState<string | undefined>();
  const [railCollapsed, setRailCollapsed] = useState(false);
  const [notice, setNotice] = useState("");
  const [scrapingdogConfigured, setScrapingdogConfigured] = useState<boolean | null>(null);
  const [matrixFilter, setMatrixFilter] = useState<"all" | "usable" | "review" | "rejected">("all");
  const [matrixQuery, setMatrixQuery] = useState("");
  const [expandedOffers, setExpandedOffers] = useState<string[]>([]);
  const matrixSort = useSort<"supplier" | "match" | "price" | "stock" | "evidence">("match");
  const allocationSort = useSort<"item" | "supplier" | "required" | "subtotal">("item");
  const auditSort = useSort<"line" | "description" | "quoted" | "computed">("line");
  const [auditFilter, setAuditFilter] = useState<string>("all");
  const [planView, setPlanView] = useState<"cards" | "table">("cards");
  const [researchDepth, setResearchDepth] = useState<ResearchDepth>("standard");
  const [proofs, setProofs] = useState<Array<ProofImage & { offerId: string }>>([]);
  const [proofBusy, setProofBusy] = useState(false);

  const applyProjectData = useCallback(
    (data: ProjectDetail, resetInputs = false) => {
      setProject(data);
      if (!inputsDirty.current || resetInputs) {
        setEditBaseRevision(data.input_revision);
        setConstraintEdits({});
        setRequirementRows(data.requirements);
        setBudgetINR(data.constraints.budget_paise != null ? String(data.constraints.budget_paise / 100) : "");
        setMaxSuppliers(data.constraints.max_suppliers != null ? String(data.constraints.max_suppliers) : "");
        setClaimItc(data.constraints.claim_itc);
      }
      if (data.optimisation?.plans?.length) {
        const rec =
          data.optimisation.plans.find((p) => p.is_recommended) ||
          data.optimisation.plans[0];
        setSelectedPlanId(previous => data.optimisation?.plans.some(p => p.id === previous) ? previous : rec.id);
      }
      if (!hydrated.current && !validTab(new URL(window.location.href).searchParams.get("tab"))) {
        setTabState(data.quotation ? "audit" : data.optimisation?.plans.length ? "optimise" : "review");
      }
      hydrated.current = true;
    },
    []
  );

  const loadData = useCallback(async (resetInputs = false) => {
    try {
      const data = await getProject(projectId);
      applyProjectData(data, resetInputs);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load project");
    } finally {
      setLoading(false);
    }
  }, [projectId, applyProjectData]);

  const draftsDirty = Object.entries(draftBuffers).some(([id, buffer]) => {
    const saved = project?.action_drafts.find(draft => draft.id === id);
    return !saved || buffer.subject !== saved.subject || buffer.body !== saved.body_markdown;
  });
  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => {
      if (inputsDirty.current || draftsDirty) { event.preventDefault(); event.returnValue = ""; }
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [draftsDirty]);

  useEffect(() => () => { stream.current?.close(); if (priorityTimer.current) clearTimeout(priorityTimer.current); }, []);

  useEffect(() => {
    let active = true;
    getHealth()
      .then((h) => {
        if (active) setScrapingdogConfigured(h.scrapingdog_configured);
      })
      .catch(() => {});
    Promise.all([getProject(projectId), createClient().auth.getUser()])
      .then(([data, auth]) => {
        if (!active) return;
        applyProjectData(data);
        if (!auth.data.user) return;
        const key = `sourcepilot:draft:${auth.data.user.id}:${projectId}`;
        setDraftStorageKey(key);
        try {
          const saved = sessionStorage.getItem(key);
          if (!saved) return;
          const draft = JSON.parse(saved);
          if (!Array.isArray(draft.requirements) || typeof draft.budget !== "string" || typeof draft.maxSuppliers !== "string") return;
          setRequirementRows(draft.requirements); setBudgetINR(draft.budget); setMaxSuppliers(draft.maxSuppliers);
          setClaimItc(draft.claimItc === true); setConstraintEdits(draft.constraints ?? {}); setDraftBuffers(draft.actionDrafts ?? {});
          setEditBaseRevision(draft.revision);
          setNotice(draft.revision !== data.input_revision ? "Recovered unsaved edits from an earlier saved revision. Review them before saving." : "Recovered your unsaved edits from this browser tab.");
        } catch { /* Browser storage may be unavailable; navigation protection remains active. */ }
      })
      .catch((e) => {
        if (active) setError(e instanceof Error ? e.message : "Failed to load project");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [projectId, applyProjectData]);

  const allOffers = useMemo(() => {
    if (!project) return [];
    return Object.values(project.offers_by_req).flat();
  }, [project]);

  const uniqueSuppliers = useMemo(() => {
    const map = new Map<string, string>();
    allOffers.forEach((o) => map.set(o.supplier_domain, o.supplier_name));
    return Array.from(map.entries()).map(([domain, name]) => ({ domain, name }));
  }, [allOffers]);

  const activePlan: PurchasingPlan | null = useMemo(() => {
    const plans = project?.optimisation?.plans || [];
    if (!plans.length) return null;
    return plans.find((p) => p.id === selectedPlanId) || plans[0];
  }, [project, selectedPlanId]);

  const canEdit = project?.role === "owner" || project?.role === "buyer";
  const canApprove = project?.role === "owner" || project?.role === "approver";
  const canDraft = canEdit || canApprove;
  const requirementsDirty = !!project && (
    JSON.stringify(requirementRows) !== JSON.stringify(project.requirements)
    || budgetINR !== (project.constraints.budget_paise != null ? String(project.constraints.budget_paise / 100) : "")
    || maxSuppliers !== (project.constraints.max_suppliers != null ? String(project.constraints.max_suppliers) : "")
    || claimItc !== project.constraints.claim_itc
    || Object.entries(constraintEdits).some(([key, value]) => JSON.stringify(value) !== JSON.stringify(project.constraints[key as keyof ProjectConstraints]))
  );
  useEffect(() => { inputsDirty.current = requirementsDirty; }, [requirementsDirty]);
  useEffect(() => {
    if (!draftStorageKey || !project) return;
    try {
      if (requirementsDirty || draftsDirty) sessionStorage.setItem(draftStorageKey, JSON.stringify({
        revision: editBaseRevision, requirements: requirementRows, budget: budgetINR, maxSuppliers,
        claimItc, constraints: constraintEdits, actionDrafts: draftBuffers,
      }));
      else sessionStorage.removeItem(draftStorageKey);
    } catch { /* Storage quota/private browsing: keep the in-memory edits and unload guard. */ }
  }, [draftStorageKey, project, editBaseRevision, requirementsDirty, draftsDirty, requirementRows, budgetINR, maxSuppliers, claimItc, constraintEdits, draftBuffers]);

  function beginOperation(message: string) {
    if (operationLock.current) return false;
    operationLock.current = true;
    setBusyMsg(message); setError(null);
    return true;
  }
  function endOperation() { operationLock.current = false; setBusyMsg(null); }
  const currentRescueInputs = JSON.stringify({ disabledSuppliers, rescueBudgetINR, rescueMaxSup });

  const watchResearch = useCallback((streamUrl: string) => {
    stream.current?.close();
    const es = new EventSource(`${API_BASE}${streamUrl}`);
    stream.current = es;
    setResearchRunId(streamUrl.match(/\/research\/([^/]+)\//)?.[1] ?? null);
    setResearchStartedAt(previous => previous ?? Date.now());
    ["account_quota", "search_started", "source_discovered", "offer_extracted", "offer_rejected", "policy_corroborated", "api_error", "credit_update", "item_progress", "optimisation_complete"].forEach(event => {
      es.addEventListener(event, (message: MessageEvent) => {
        try { setLiveEvents(previous => [...previous.slice(-199), { event, data: JSON.parse(message.data) }]); }
        catch { /* Ignore a malformed event; persisted status remains authoritative. */ }
      });
    });
    const finish = async () => { es.close(); stream.current = null; setResearchRunId(null); setResearchStartedAt(null); await loadData(); endOperation(); };
    es.addEventListener("done", (message: MessageEvent) => {
      try {
        const result = JSON.parse(message.data);
        if (result.status && result.status !== "completed") setError(`Research ${result.status}: ${result.error ?? "Review saved inputs and retry when ready."}`);
      } catch { /* A completed legacy event may not contain status. */ }
      void finish();
    });
    ["failed", "superseded", "cancelled"].forEach(event => es.addEventListener(event, () => {
      setError(`Research ${event}. Saved inputs and earlier results are retained.`); void finish();
    }));
    es.onopen = () => setBusyMsg("Live research connected · results are saved as they complete.");
    es.onerror = () => {
      setBusyMsg("Connection interrupted · reconnecting to saved research. Do not start another run.");
      void getLatestResearch(projectId).then(({ run }) => {
        if (run && !["pending", "queued", "running"].includes(run.status)) {
          if (run.status !== "completed") setError(`Research ${run.status}: ${run.error ?? "Review saved inputs before retrying."}`);
          void finish();
        }
      }).catch(() => { /* Native EventSource keeps retrying a temporary connection failure. */ });
    };
  }, [loadData, projectId]);

  useEffect(() => {
    let active = true;
    getLatestResearch(projectId).then(({ run }) => {
      if (active && run && ["pending", "queued", "running"].includes(run.status)) {
        operationLock.current = true;
        setBusyMsg("Reconnecting to saved research…");
        watchResearch(`/api/v1/research/${run.id}/events`);
      }
    }).catch(() => { /* Project loading displays connection failures; this is optional recovery. */ });
    return () => { active = false; };
  }, [projectId, watchResearch]);

  async function handleSaveRequirementsAndResearch(runLive: boolean) {
    if (!canEdit) { setError("Your project role can review this workspace but cannot edit requirements or run research."); return; }
    if (!project || !beginOperation(runLive ? "Starting supplier research…" : "Saving requirements…")) return;
    let watching = false;
    try {
      if (draftsDirty) throw new Error("Save your edited action drafts before changing requirements.");
      if (requirementRows.some(r => !r.item_name.trim() || !Number.isInteger(r.quantity) || r.quantity < 1))
        throw new Error("Every requirement needs an item name and a positive whole-number quantity.");
      const updatedConstraints = {
        ...project.constraints,
        ...constraintEdits,
        budget_paise: budgetINR ? Math.round(Number(budgetINR) * 100) : null,
        max_suppliers: maxSuppliers ? Number(maxSuppliers) : null,
        claim_itc: claimItc,
      };
      if (requirementsDirty) {
        await updateRequirements(projectId, requirementRows, updatedConstraints, editBaseRevision);
        inputsDirty.current = false;
        await loadData(true);
        setNotice("Requirements saved. Earlier plans and approvals are retained as history.");
      }
      if (!runLive) return;
      setTab("research");
      setLiveEvents([]);
      const { stream_url } = await startLiveResearch(projectId, undefined, researchDepth);
      watchResearch(stream_url);
      watching = true;
    } catch (e) {
      setError(e instanceof Error ? e.message : "Operation failed. Your edits are retained.");
    } finally { if (!watching) endOperation(); }
  }

  async function handleCaptureProofPack() {
    if (!activePlan) return;
    const uniqueCount = new Set(activePlan.line_items.map(l => l.offer_url)).size;
    if (uniqueCount === 0) return;
    if (!beginOperation(`Capturing ${uniqueCount} live listing screenshots (${uniqueCount * 5} credits)…`)) return;
    setProofBusy(true);
    try {
      const res = await capturePlanProofPack(projectId, activePlan.id);
      const nextProofs = res.proofs.map(p => ({
        offerId: p.offer_id,
        src: p.image_data_url,
        alt: `Screenshot proof for ${p.item_name} (${p.supplier_name})`,
        capturedAt: p.captured_at,
        sourceUrl: p.source_url,
      }));
      setProofs(nextProofs);
      if (res.failed.length > 0 && nextProofs.length === 0) {
        setError(`Screenshot capture failed for ${res.failed.length} URL(s). No visual proof was attached.`);
      } else if (res.failed.length > 0) {
        setNotice(`Captured ${nextProofs.length} screenshots (${res.credits_consumed} credits); ${res.failed.length} URL(s) could not be captured.`);
      } else {
        setNotice(`Captured ${nextProofs.length} visual proof screenshots (${res.credits_consumed} credits). Attached to Approval Report & Evidence Dialog.`);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Visual proof capture failed.");
    } finally {
      setProofBusy(false);
      endOperation();
    }
  }

  async function handleReoptimise(weights?: OptimisationWeights) {
    if (!canEdit) { setError("Your project role cannot change optimisation priorities."); return; }
    if (!beginOperation("Updating your purchasing plans…")) return;
    try {
      if (requirementsDirty || draftsDirty) throw new Error("Save requirement and action draft edits before changing plans.");
      const result = await runOptimise(projectId, weights ?? project?.optimisation?.applied_weights ?? undefined, undefined, project?.input_revision);
      setProject(previous => previous ? { ...previous, optimisation: result } : previous);
      const selected = result.plans.find(plan => plan.is_recommended) ?? result.plans[0];
      setSelectedPlanId(selected?.id ?? null);
      await loadData();
      setNotice("Plan updated · solver " + result.duration_ms + " ms. Review the saved strategy before approval.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Optimisation failed");
      await loadData();
    } finally { endOperation(); }
  }

  function queuePriorityUpdate(weights: OptimisationWeights) {
    if (!canEdit || requirementsDirty || draftsDirty) { setError("Save pending edits before changing priorities."); return; }
    if (operationLock.current && priorityPhaseRef.current !== "debouncing") { setError("Finish the current action before changing priorities."); return; }
    operationLock.current = true;
    priorityPhaseRef.current = "debouncing"; setPriorityPhase("debouncing"); setPendingWeights(weights);
    setBusyMsg("Applying your priorities…"); setError(null);
    if (priorityTimer.current) clearTimeout(priorityTimer.current);
    priorityTimer.current = setTimeout(async () => {
      priorityPhaseRef.current = "solving"; setPriorityPhase("solving");
      try {
        const result = await runOptimise(projectId, weights, undefined, project?.input_revision);
        setProject(previous => previous ? { ...previous, optimisation: result } : previous);
        setSelectedPlanId(result.plans.find(plan => plan.is_recommended)?.id ?? result.plans[0]?.id ?? null);
        if (result.plans.some(plan => plan.strategy_name === "balanced_pareto")) setNotice("Priorities applied to the saved balanced plan · solver " + result.duration_ms + " ms.");
        else setError("Balanced solve " + result.solver_status + ". No balanced plan was saved for these priorities. Adjust and retry.");
      } catch (error) {
        setError(error instanceof Error ? error.message : "Could not apply priorities. Saved weights are shown; retry your change.");
        await loadData();
      } finally {
        setPendingWeights(null); priorityPhaseRef.current = null; setPriorityPhase(null); endOperation();
      }
    }, 180);
  }

  async function handleOverrideAlternative(offerId: string, label = "Approved by buyer in matrix") {
    if (!canEdit) { setError("A buyer or owner must approve offers or requirement alternatives."); return; }
    if (!beginOperation("Approving offer and updating plans…")) return;
    try {
      if (requirementsDirty || draftsDirty) throw new Error("Save your edits before approving an offer.");
      await overrideOfferMatch(projectId, offerId, { approved: true, dismissed: false, reason: label, expected_revision: project?.input_revision });
      await loadData();
      setNotice("Offer approved for optimisation and purchasing plans refreshed.");
    } catch (e) { setError(e instanceof Error ? e.message : "Override failed"); await loadData(); }
    finally { endOperation(); }
  }

  async function handleDismissOffer(offerId: string, dismissed: boolean) {
    if (!canEdit) { setError("A buyer or owner must remove or restore offers."); return; }
    if (!beginOperation(dismissed ? "Removing offer from comparison…" : "Restoring offer…")) return;
    try {
      if (requirementsDirty || draftsDirty) throw new Error("Save pending edits first.");
      await overrideOfferMatch(projectId, offerId, {
        dismissed,
        reason: dismissed ? "Removed by buyer in matrix" : "Restored by buyer in matrix",
        expected_revision: project?.input_revision,
      });
      await loadData();
      setNotice(dismissed ? "Offer removed from active comparison." : "Offer restored to active comparison.");
    } catch (e) { setError(e instanceof Error ? e.message : "Failed to update offer visibility"); await loadData(); }
    finally { endOperation(); }
  }

  async function handleClearAllRejected(offerIds: string[]) {
    if (!canEdit || !offerIds.length) return;
    if (!beginOperation(`Removing ${offerIds.length} hard rejected offer(s)…`)) return;
    try {
      if (requirementsDirty || draftsDirty) throw new Error("Save pending edits first.");
      let revision = project?.input_revision;
      for (const oid of offerIds) {
        const result = await overrideOfferMatch(projectId, oid, { dismissed: true, reason: "Bulk cleared hard-rejected offers", expected_revision: revision });
        revision = result.input_revision;
      }
      await loadData();
      setNotice(`Removed ${offerIds.length} hard rejected offer(s). Use 'Show removed' anytime to restore them.`);
    } catch (e) { setError(e instanceof Error ? e.message : "Could not clear rejected offers"); await loadData(); }
    finally { endOperation(); }
  }

  async function handleRelaxDeliveryDeadline() {
    if (!canEdit || !project) return;
    if (!beginOperation("Removing delivery deadline cap and re-solving…")) return;
    try {
      if (requirementsDirty || draftsDirty) throw new Error("Save pending edits before changing constraints.");
      const nextConstraints = { ...project.constraints, delivery_deadline_days: null };
      await updateRequirements(projectId, project.requirements, nextConstraints, project.input_revision);
      await loadData(true);
      await runOptimise(projectId, project.optimisation?.applied_weights ?? undefined, undefined);
      await loadData(true);
      setNotice("Cleared hard delivery deadline cap and refreshed purchasing plans.");
    } catch (e) { setError(e instanceof Error ? e.message : "Failed to relax delivery deadline"); }
    finally { endOperation(); }
  }

  async function handleVerifySellerTrust(supplierName: string, supplierDomain: string) {
    if (trustBusyDomain) return;
    setTrustBusyDomain(supplierDomain);
    setError(null);
    try {
      const report = await verifySupplierTrust({
        supplier_name: supplierName,
        supplier_domain: supplierDomain,
      });
      setTrustByDomain(prev => ({ ...prev, [supplierDomain]: report }));
      setNotice(
        report.found && report.place
          ? `Verified seller profile for ${report.place.title || supplierName} (${report.credits_consumed} cr).`
          : `No verified Google Maps business listing matched "${supplierName}" (${report.credits_consumed} cr).`
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "Seller trust check failed.");
    } finally {
      setTrustBusyDomain(null);
    }
  }

  async function handleRunRescue() {
    if (!canEdit) { setError("Your project role cannot create recovery scenarios."); return; }
    if (!beginOperation("Running a recovery scenario…")) return;
    try {
      if (requirementsDirty) throw new Error("Save requirement edits before simulating a scenario.");
      const captured = currentRescueInputs;
      const res = await runRescueSimulation(projectId, {
        disabled_suppliers: disabledSuppliers,
        new_budget_paise: rescueBudgetINR ? Math.round(Number(rescueBudgetINR) * 100) : null,
        new_max_suppliers: rescueMaxSup ? Number(rescueMaxSup) : null,
      });
      setRescueResult(res);
      setRescueInputs(captured);
    } catch (e) { setError(e instanceof Error ? e.message : "Recovery simulation failed"); }
    finally { endOperation(); }
  }

  async function handleDraftAction(draftType: string, supplierDomain?: string) {
    if (!canDraft) { setError("Your project role can read and comment but cannot prepare action drafts."); return; }
    if (!beginOperation("Preparing a draft for review…")) return;
    try {
      if (requirementsDirty || draftsDirty) throw new Error("Save your pending requirement and draft edits first.");
      await generateActionDraft(projectId, draftType, supplierDomain, activePlan?.id);
      await loadData();
      setTab("actions");
    } catch (e) { setError(e instanceof Error ? e.message : "Failed to generate draft"); }
    finally { endOperation(); }
  }

  function checkExport(event: React.MouseEvent<HTMLAnchorElement>) {
    if (requirementsDirty || draftsDirty || operationLock.current) {
      event.preventDefault();
      setError("Save pending edits and wait for the current operation before exporting this revision.");
    }
  }

  function selectPlan(id: string) {
    if (draftsDirty || requirementsDirty || operationLock.current) {
      setError("Save pending edits and finish the current action before selecting a different plan.");
      return;
    }
    setSelectedPlanId(id);
  }

  // Keyboard shortcuts: 1/2/3 switch stages, [ toggles the summary rail, / focuses the offer search.
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (target && (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName) || target.closest("dialog[open]"))) return;
      const stageKeys: Record<string, TabKey> = { "1": "review", "2": "optimise", "3": "actions" };
      if (stageKeys[event.key]) { event.preventDefault(); setTab(stageKeys[event.key]); }
      else if (event.key === "[") { event.preventDefault(); setRailCollapsed(collapsed => !collapsed); }
      else if (event.key === "/") {
        const search = document.getElementById("matrix-search");
        if (search) { event.preventDefault(); search.focus(); }
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  if (loading) {
    return (
      <div className="mx-auto max-w-7xl px-4 py-10 sm:px-6" aria-busy="true">
        <div className="h-10 w-72 animate-pulse rounded-lg bg-slate-200" />
        <div className="mt-6 h-80 animate-pulse rounded-2xl bg-slate-200" />
      </div>
    );
  }

  if (!project) {
    return (
      <div className="mx-auto max-w-4xl px-4 py-12 text-center">
        <p className="text-red-600">{error || "Project not found."}</p>
      </div>
    );
  }

  const hasDemoOffers = allOffers.some((o) => o.is_demo_cached);
  const activeOffers = allOffers.filter((o) => !project.matches_by_offer[o.id]?.user_dismissed);
  const dismissedOffersCount = allOffers.length - activeOffers.length;
  const rejectedOffers = activeOffers.filter(
    (o) => project.matches_by_offer[o.id]?.match_status === "incompatible"
  );
  const matchCounts = activeOffers.reduce((counts, offer) => {
    const status = project.matches_by_offer[offer.id]?.match_status;
    const bucket = status === "exact_match" || status === "spec_equivalent" || project.matches_by_offer[offer.id]?.user_override_approved ? "usable" : status === "incompatible" ? "rejected" : "review";
    counts[bucket] += 1;
    return counts;
  }, { usable: 0, review: 0, rejected: 0 });

  const baseline = project.optimisation?.naive_baseline_paise;
  const savings = baseline != null && activePlan ? baseline - activePlan.total_known_cost_paise : null;
  const headroom = project.constraints.budget_paise != null && activePlan ? project.constraints.budget_paise - activePlan.total_known_cost_paise : null;
  const stage = tab === "review" ? "requirements" : tab === "actions" ? "approve" : "compare";
  const readiness = activePlan?.decision_readiness ?? (!activePlan ? "incomplete" : headroom != null && headroom < 0 ? "over_budget" : activePlan.is_partial ? "incomplete" : "needs_verification");
  const coverage = evidenceCoverage(activePlan?.evidence_confirmed_ratio);
  const approvedDrafts = project.action_drafts.filter(draft => draft.user_approved).length;
  const tabs: Array<{ key: TabKey; label: string; count?: number }> = [
    { key: "review", label: "Requirements" },
    { key: "research", label: "Research activity" },
    { key: "compare", label: "Offers & rejections", count: rejectedOffers.length },
    { key: "optimise", label: "Plans & carts", count: project.optimisation?.plans.length },
    { key: "audit", label: "Quotation audit" },
    { key: "rescue", label: "Recovery scenarios" },
    { key: "actions", label: "Review & approve" },
  ];
  const stages = [
    { key: "review", stage: "requirements", label: "Requirements", hint: `${project.requirements.length} item${project.requirements.length === 1 ? "" : "s"}` },
    { key: "optimise", stage: "compare", label: "Compare", hint: project.optimisation?.plans.length ? `${project.optimisation.plans.length} plans` : allOffers.length ? `${allOffers.length} offers` : "No offers yet" },
    { key: "actions", stage: "approve", label: "Approve", hint: project.action_drafts.length ? `${approvedDrafts}/${project.action_drafts.length} drafts approved` : "Sign-off" },
  ] as const;
  const closeMenu = (event: React.KeyboardEvent<HTMLDetailsElement>) => {
    if (event.key === "Escape" && event.currentTarget.open) { event.currentTarget.open = false; event.currentTarget.querySelector("summary")?.focus(); }
  };

  const stockRank = { in_stock: 0, low_stock: 1, unknown: 2, out_of_stock: 3 } as const;
  const q = matrixQuery.trim().toLowerCase();
  const groups = project.requirements.map(req => {
    const rows = (project.offers_by_req[req.id || ""] || []).map(off => {
      const match = project.matches_by_offer[off.id];
      const status = match?.match_status || "unknown";
      const dismissed = !!match?.user_dismissed;
      const bucket = status === "exact_match" || status === "spec_equivalent" || match?.user_override_approved ? "usable" : status === "incompatible" ? "rejected" : "review";
      return { off, match, status, bucket, dismissed };
    }).filter(row => (showDismissed || !row.dismissed)
      && (matrixFilter === "all" || row.bucket === matrixFilter)
      && (!q || `${req.item_name} ${row.off.supplier_name} ${row.off.raw_title} ${row.off.supplier_domain}`.toLowerCase().includes(q)))
      .sort((a, b) => {
  const value = (row: typeof a) => matrixSort.key === "supplier" ? row.off.supplier_name
          : matrixSort.key === "price" ? row.off.gross_unit_pack_price_paise ?? row.off.unit_pack_price_paise
          : matrixSort.key === "stock" ? stockRank[row.off.stock_status] ?? 9
          : matrixSort.key === "evidence" ? row.off.evidence.length
          : matchMeta[row.status]?.rank ?? 9;
        return compareValues(value(a), value(b), matrixSort.dir) || compareValues(matchMeta[a.status]?.rank, matchMeta[b.status]?.rank, "asc");
      });
    return { req, rows };
  }).filter(group => group.rows.length > 0);
  const visibleIds = groups.flatMap(g => g.rows.map(r => r.off.id));
  const allExpanded = visibleIds.length > 0 && visibleIds.every(id => expandedOffers.includes(id));
  const comparePlans = project.optimisation?.plans ?? [];
  const metric = (label: string, get: (p: PurchasingPlan) => number | null | undefined, format: (v: number | null | undefined) => string, best: "min" | "max" | null) => {
    const values = comparePlans.map(get).filter((v): v is number => typeof v === "number");
    const target = best && values.length > 1 ? (best === "min" ? Math.min(...values) : Math.max(...values)) : null;
    const unique = target !== null && values.filter(v => v === target).length < values.length;
    return { label, cells: comparePlans.map(p => { const v = get(p); return { text: format(v), best: unique && v === target }; }) };
  };
  const planMetricRows = [
    metric("Known landed cost", p => p.total_known_cost_paise, formatINR, "min"),
    metric("Items", p => p.total_items_cost_paise, formatINR, "min"),
    metric("Shipping", p => hasUnknownShipping(p) ? null : p.total_shipping_paise, formatINR, "min"),
    metric("Pack excess waste", p => p.excess_pack_waste_paise, formatINR, "min"),
    metric("Suppliers", p => p.supplier_count, v => v == null ? "Unknown" : String(v), "min"),
    metric("Evidence coverage", p => evidenceCoverage(p.evidence_confirmed_ratio), v => v == null ? "Unknown" : `${v.toFixed(0)}%`, "max"),
    metric("Max verified delivery", p => p.max_verified_delivery_days, v => v == null ? "Unknown" : `${v} days`, "min"),
    metric("Unverified charges", p => p.unverified_charge_flags.length, v => v == null ? "Unknown" : String(v), "min"),
  ];
  return (
    <div className="project-workspace mx-auto max-w-[1680px] px-4 py-5 sm:px-6">
      {/* Header */}
      <div className="workspace-heading flex flex-wrap items-end justify-between gap-3 pb-4">
        <div className="min-w-0">
          <nav aria-label="Breadcrumb" className="text-xs text-slate-500"><Link href="/dashboard" className="font-medium hover:text-teal-800 hover:underline">Dashboard</Link><span aria-hidden="true" className="mx-1.5">/</span><span>Request</span></nav>
          <div className="mt-1 flex flex-wrap items-center gap-2">
            <h1 className="min-w-0 break-words text-xl font-bold tracking-tight text-slate-900 sm:text-2xl">{project.title}</h1>
            {hasDemoOffers && <span className="sp-pill sp-pill--warn">Offline demo snapshot</span>}
            {project.role && <span className="sp-pill sp-pill--neutral capitalize">{project.role}</span>}
          </div>
          <p className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs text-slate-600">
            <span>Status <strong className="font-semibold text-slate-800">{project.status.replaceAll("_", " ")}</strong></span>
            <span>{project.requirements.length} requirements</span>
            <span>Budget <strong className="font-semibold tabular-nums text-slate-800">{project.constraints.budget_paise != null ? formatINR(project.constraints.budget_paise) : "No cap"}</strong></span>
            <span>Max suppliers <strong className="font-semibold text-slate-800">{project.constraints.max_suppliers ?? "Unlimited"}</strong></span>
          </p>
        </div>
      </div>

      {/* Sticky decision bar */}
      <div style={{ top: "var(--app-header-height, 64px)" }} className="decision-bar sticky z-20 -mx-4 border-y border-slate-200 bg-white/95 px-4 py-2.5 shadow-[0_6px_16px_-12px_rgb(15_23_42/0.35)] backdrop-blur sm:mx-0 sm:rounded-xl sm:border sm:px-4">
        <div className="flex items-center gap-3 lg:gap-5">
          <nav aria-label="Buying stages" className="hidden shrink-0 items-center gap-1 lg:flex">
            {stages.map((item, index) => <div key={item.key} className="flex items-center gap-1">
              {index > 0 && <span aria-hidden="true" className="h-px w-4 bg-slate-300" />}
              <button type="button" onClick={() => setTab(item.key)} aria-current={stage === item.stage ? "step" : undefined} className="sp-step">
                <span className="sp-step__num">{index + 1}</span>
                <span className="text-left leading-tight">{item.label}<span className="block text-[11px] font-medium text-slate-500">{item.hint}</span></span>
              </button>
            </div>)}
          </nav>
          <div className="hidden h-9 w-px bg-slate-200 lg:block" aria-hidden="true" />
          <div className="min-w-0 flex-1">
            <p className="truncate text-[11px] font-medium text-slate-500">Known landed cost · {activePlan?.label ?? "No selected plan"}</p>
            <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1">
              <strong key={`${activePlan?.id}-${activePlan?.total_known_cost_paise}`} className="sp-flash px-0.5 text-lg tracking-tight tabular-nums sm:text-xl">{formatINR(activePlan?.total_known_cost_paise)}</strong>
              <ReadinessBadge readiness={readiness} />
              {headroom !== null
                ? <span className={`sp-pill hidden tabular-nums sm:inline-flex ${headroom < 0 ? "sp-pill--danger" : "sp-pill--neutral"}`}>{headroom < 0 ? "Over budget by " : "Headroom "}{formatINR(Math.abs(headroom))}</span>
                : activePlan && <span className="sp-pill sp-pill--neutral hidden sm:inline-flex">No budget cap</span>}
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            {!activePlan && allOffers.length > 0 && !requirementsDirty
              ? <button type="button" onClick={() => handleReoptimise()} disabled={!canEdit || !!busyMsg || draftsDirty} className="sp-button sp-button--primary"><RefreshCw className="hidden h-4 w-4 sm:block" aria-hidden="true" />Recalculate plans</button>
              : tab === "review" || !activePlan
              ? <button type="button" onClick={() => handleSaveRequirementsAndResearch(true)} disabled={!canEdit || !!busyMsg || draftsDirty} className="sp-button sp-button--primary"><Play className="hidden h-4 w-4 sm:block" aria-hidden="true" />Find offers</button>
              : <button type="button" className="sp-button sp-button--primary" disabled={!!busyMsg} onClick={() => setTab(tab === "actions" ? "optimise" : "actions")}>{tab === "actions" ? "Compare plans" : readiness === "ready" ? "Review approval" : "Review issues"}<ArrowRight className="hidden h-4 w-4 sm:block" aria-hidden="true" /></button>}
            <details className="relative no-print" onKeyDown={closeMenu}>
              <summary className="sp-button w-11 cursor-pointer list-none px-0 [&::-webkit-details-marker]:hidden" aria-label="More workspace actions"><MoreHorizontal className="h-5 w-5" aria-hidden="true" /></summary>
              <div className="absolute right-0 top-full z-30 mt-2 grid w-64 gap-1 rounded-xl border border-slate-200 bg-white p-2 shadow-xl">
                <button type="button" className="sp-button sp-button--ghost justify-start" disabled={!canEdit || !!busyMsg || requirementsDirty || draftsDirty} onClick={() => handleReoptimise()}><RefreshCw className="h-4 w-4" aria-hidden="true" />Re-solve saved inputs</button>
                <button type="button" className="sp-button sp-button--ghost justify-start" disabled={!canEdit || !!busyMsg || draftsDirty} onClick={() => handleSaveRequirementsAndResearch(true)}><Play className="h-4 w-4" aria-hidden="true" />Run live research</button>
                {activePlan && <><div className="my-1 h-px bg-slate-100" aria-hidden="true" /><a onClick={checkExport} className="sp-button sp-button--ghost justify-start" href={`${API_BASE}/api/v1/projects/${projectId}/export?format=csv&plan_id=${activePlan.id}`}><Download className="h-4 w-4" aria-hidden="true" />Export CSV</a><a onClick={checkExport} className="sp-button sp-button--ghost justify-start" href={`${API_BASE}/api/v1/projects/${projectId}/export?format=md&plan_id=${activePlan.id}`}><FileText className="h-4 w-4" aria-hidden="true" />Export approval report</a></>}
              </div>
            </details>
          </div>
        </div>
      </div>

      <div className="space-y-2 pt-3 empty:hidden">
        {(requirementsDirty || draftsDirty) && <div role="status" className="sp-callout sp-callout--warn flex flex-wrap items-center gap-x-3 gap-y-1"><span>Unsaved {requirementsDirty ? "requirement / constraint" : "action draft"} edits · retained when switching stages. Save before leaving or exporting.</span><button type="button" className="min-h-11 font-semibold underline" onClick={() => setTab(requirementsDirty ? "review" : "actions")}>Review edits</button></div>}
        {!canEdit && <p className="sp-callout text-slate-700">Project role: <strong>{project.role ?? "Checking access"}</strong>. You can review saved requirements, plans and evidence{canApprove ? " and approve drafts" : ""}; editing and research require buyer access.</p>}
        {scrapingdogConfigured === false && (
          <div role="status" className="sp-callout sp-callout--warn flex flex-wrap items-center justify-between gap-3 no-print">
            <span>Live supplier research requires a Scrapingdog API key. Offline demo benchmarks remain available without credits.</span>
            <Link href="/settings" className="font-semibold text-teal-800 underline">Configure Scrapingdog in Settings →</Link>
          </div>
        )}
        {notice && <p role="status" className="sp-callout sp-callout--brand">{notice}</p>}
        {busyMsg && (
          <div role="status" className="sp-callout sp-callout--brand flex items-center gap-2 font-medium">
            <RefreshCw className="h-4 w-4 animate-spin" aria-hidden="true" />{busyMsg}
          </div>
        )}
        {error && <div role="alert" className="sp-callout sp-callout--danger">{error}</div>}
      </div>

      <div className={`workspace-split mt-4 grid items-start gap-5 ${railCollapsed ? "lg:grid-cols-[64px_minmax(0,1fr)]" : "lg:grid-cols-[248px_minmax(0,1fr)]"}`}>
        <aside className="workspace-rail sp-card p-2 lg:sticky lg:top-[calc(var(--app-header-height,64px)+5.5rem)]" aria-label="Workspace summary">
          <nav aria-label="Buying stages" className="grid grid-cols-3 gap-1 lg:hidden">
            {stages.map((item, index) => <button key={item.key} type="button" onClick={() => setTab(item.key)} aria-current={stage === item.stage ? "step" : undefined} className="sp-step justify-center gap-1.5 px-1 text-xs sm:text-sm">
              <span className="sp-step__num hidden min-[400px]:inline-grid">{index + 1}</span><span className="truncate">{item.label}</span>
            </button>)}
          </nav>
          <button type="button" className="sp-button sp-button--ghost hidden w-full justify-start text-xs lg:inline-flex" aria-label={railCollapsed ? "Expand workspace summary" : "Collapse workspace summary"} aria-expanded={!railCollapsed} aria-controls="workspace-summary" onClick={() => setRailCollapsed(!railCollapsed)}>
            {railCollapsed ? <PanelLeftOpen className="h-4 w-4" aria-hidden="true" /> : <><PanelLeftClose className="h-4 w-4" aria-hidden="true" />Collapse summary</>}
          </button>
          {railCollapsed && <div className="mt-2 hidden flex-col items-center gap-3 pb-2 lg:flex" aria-hidden="true">
            <span title={hasDemoOffers ? "Offline demo" : "Research evidence"} className={`h-2.5 w-2.5 rounded-full ${hasDemoOffers ? "bg-amber-500" : allOffers.length ? "bg-teal-600" : "bg-slate-300"}`} />
            <span title="Rejected offers" className="text-[11px] font-bold tabular-nums text-red-700">{rejectedOffers.length}</span>
          </div>}
          <div id="workspace-summary" className={railCollapsed ? "hidden" : "mt-1 hidden border-t border-slate-100 px-2 pb-2 pt-4 lg:block"}>
            <span className={`sp-pill ${hasDemoOffers ? "sp-pill--warn" : allOffers.length ? "sp-pill--brand" : "sp-pill--neutral"}`}><span className="sp-dot" aria-hidden="true" />{hasDemoOffers ? "Offline demo" : allOffers.length ? "Research evidence" : "Awaiting research"}</span>
            <dl className="mt-4 space-y-4 text-sm">
              <div><dt className="sp-kpi-label">Selected plan</dt><dd className="mt-0.5 text-lg font-bold tabular-nums">{formatINR(activePlan?.total_known_cost_paise)}</dd><dd className="text-xs text-slate-500">Budget {project.constraints.budget_paise == null ? "not set" : <span className="tabular-nums">{formatINR(project.constraints.budget_paise)}</span>}</dd></div>
              <div><dt className="sp-kpi-label">{savings != null && savings < 0 ? "Extra vs. naive baseline" : "Savings vs. naive baseline"}</dt><dd className={`mt-0.5 font-semibold tabular-nums ${savings != null && savings < 0 ? "text-amber-800" : "text-teal-800"}`}>{savings == null ? "Unknown" : formatINR(Math.abs(savings))}</dd></div>
              <div className="grid grid-cols-2 gap-3"><div><dt className="sp-kpi-label">Suppliers</dt><dd className="mt-0.5 font-semibold tabular-nums">{activePlan?.supplier_count ?? "—"}</dd></div><div><dt className="sp-kpi-label">Field evidence</dt><dd className="mt-0.5 font-semibold tabular-nums">{coverage == null ? "Unknown" : coverage.toFixed(0) + "%"}</dd></div></div>
              {coverage != null && <div aria-hidden="true" className="h-1.5 overflow-hidden rounded-full bg-slate-100"><div className={`h-full rounded-full ${coverage >= 80 ? "bg-teal-600" : "bg-amber-500"}`} style={{ width: `${coverage}%` }} /></div>}
              <div><dt className="sp-kpi-label">Offer gate</dt><dd className="mt-1 flex flex-wrap gap-1.5"><span className="sp-pill sp-pill--ok tabular-nums">{matchCounts.usable} usable</span><span className="sp-pill sp-pill--warn tabular-nums">{matchCounts.review} review</span><span className="sp-pill sp-pill--danger tabular-nums">{matchCounts.rejected} rejected</span></dd></div>
            </dl>
            <p className="mt-4 text-xs leading-relaxed text-slate-500">Unknown charges and missing evidence need confirmation before sign-off.</p>
            <details className="mt-3 border-t border-slate-100 pt-2 text-xs text-slate-600">
              <summary className="flex min-h-9 cursor-pointer items-center font-semibold"><Keyboard className="h-3.5 w-3.5" aria-hidden="true" />Shortcuts</summary>
              <dl className="mt-1 grid grid-cols-[auto_1fr] items-center gap-x-2 gap-y-1.5">
                <dt className="flex gap-1"><kbd>1</kbd><kbd>2</kbd><kbd>3</kbd></dt><dd>Switch stage</dd>
                <dt><kbd>[</kbd></dt><dd>Toggle this panel</dd>
                <dt><kbd>/</kbd></dt><dd>Search offers</dd>
              </dl>
            </details>
          </div>
        </aside>
        <div className="workspace-canvas min-w-0">
          <div key={tab} className="sp-fade-in mb-3 flex flex-wrap items-baseline justify-between gap-2"><h2 className="text-lg font-bold tracking-tight sm:text-xl">{tabs.find(t => t.key === tab)?.label}</h2><span className="text-xs text-slate-500 tabular-nums">{project.requirements.length} requirements · {allOffers.length} offers</span></div>
          {stage === "compare" && <nav className="-mx-1 mb-4 flex gap-1 overflow-x-auto border-b border-slate-200 px-1 no-print" aria-label="Comparison tools">{tabs.filter(item => !["review", "actions"].includes(item.key)).map(item => <button type="button" key={item.key} className={`-mb-px inline-flex min-h-11 shrink-0 items-center gap-1.5 border-b-2 px-3 text-sm font-semibold transition-colors ${tab === item.key ? "border-teal-700 text-teal-900" : "border-transparent text-slate-500 hover:border-slate-300 hover:text-slate-800"}`} aria-current={tab === item.key ? "page" : undefined} onClick={() => setTab(item.key)}>{item.label}{item.count != null && item.count > 0 && <span className={`rounded-full px-1.5 text-[11px] tabular-nums ${item.key === "compare" ? "bg-red-100 text-red-800" : "bg-slate-100 text-slate-700"}`}>{item.count}</span>}</button>)}</nav>}
      {/* TAB 1: Requirements Review */}
      {tab === "review" && (
        <div className="space-y-5">
          <fieldset disabled={!canEdit} className="space-y-5"><legend className="sr-only">Saved requirement and constraint editor</legend>
          <div className="sp-card grid gap-4 p-4 sm:grid-cols-2 sm:p-5 xl:grid-cols-4">
            <div>
              <label htmlFor="edit-budget" className="block text-sm font-semibold text-slate-800">
                Max Budget (INR)
              </label>
              <input
                id="edit-budget"
                type="number"
                value={budgetINR}
                onChange={(e) => setBudgetINR(e.target.value)}
                placeholder="35000"
                className="sp-input"
              />
            </div>
            <div>
              <label htmlFor="edit-maxsup" className="block text-sm font-semibold text-slate-800">
                Max Suppliers
              </label>
              <input
                id="edit-maxsup"
                type="number"
                min={1}
                max={20}
                value={maxSuppliers}
                onChange={(e) => setMaxSuppliers(e.target.value)}
                placeholder="3"
                className="sp-input"
              />
            </div>
            <div className="flex items-end">
              <label htmlFor="edit-itc" className="inline-flex min-h-11 items-center gap-2 text-sm text-slate-700">
                <input
                  type="checkbox"
                  id="edit-itc"
                  checked={claimItc}
                  onChange={(e) => setClaimItc(e.target.checked)}
                  className="h-4 w-4 accent-teal-600"
                />
                Model Net-of-GST (ITC Claimable)
              </label>
            </div>
            <div className="flex flex-wrap items-end gap-2 sm:col-span-2 xl:col-span-1 xl:justify-end">
              <button
                type="button"
                onClick={() => handleSaveRequirementsAndResearch(false)}
                disabled={!!busyMsg}
                className="sp-button flex-1 xl:flex-none"
              >
                Save requirements
              </button>
              <button
                type="button"
                onClick={() => handleReoptimise()}
                disabled={!!busyMsg || requirementsDirty}
                className="sp-button sp-button--dark flex-1 xl:flex-none"
              >
                Re-solve plan
              </button>
            </div>
          </div>

          <RequirementGrid requirements={requirementRows} onChange={setRequirementRows} disabled={!!busyMsg} />
          <details className="sp-card p-4 sm:p-5">
            <summary className="flex min-h-11 cursor-pointer items-center text-sm font-semibold">Destination, delivery and supplier constraints</summary>
            <div className="mt-4 grid gap-4 sm:grid-cols-2">
              <div><label htmlFor="delivery-pincode" className="text-sm font-semibold">Delivery pincode</label><input id="delivery-pincode" className="sp-input" inputMode="numeric" value={constraintEdits.delivery_pincode ?? project.constraints.delivery_pincode ?? ""} disabled={!!busyMsg} onChange={e => setConstraintEdits(previous => ({ ...previous, delivery_pincode: e.target.value || null }))} /></div>
              <div><label htmlFor="delivery-deadline" className="text-sm font-semibold">Delivery deadline (days)</label><input id="delivery-deadline" type="number" min={1} max={180} className="sp-input" value={constraintEdits.delivery_deadline_days === undefined ? project.constraints.delivery_deadline_days ?? "" : constraintEdits.delivery_deadline_days ?? ""} disabled={!!busyMsg} onChange={e => setConstraintEdits(previous => ({ ...previous, delivery_deadline_days: e.target.value ? Number(e.target.value) : null }))} /></div>
              <label htmlFor="require-gst-invoice" className="flex min-h-11 items-center gap-2 text-sm"><input id="require-gst-invoice" type="checkbox" checked={constraintEdits.require_gst_invoice ?? project.constraints.require_gst_invoice} disabled={!!busyMsg} onChange={e => setConstraintEdits(previous => ({ ...previous, require_gst_invoice: e.target.checked }))} />Require a GST invoice</label>
              <div><label htmlFor="excluded-suppliers" className="text-sm font-semibold">Exclude supplier domains</label><input id="excluded-suppliers" className="sp-input" placeholder="example.in, supplier.in" value={(constraintEdits.excluded_supplier_domains ?? project.constraints.excluded_supplier_domains).join(", ")} disabled={!!busyMsg} onChange={e => setConstraintEdits(previous => ({ ...previous, excluded_supplier_domains: e.target.value.split(",").map(domain => domain.trim()).filter(Boolean) }))} /><p className="mt-1 text-xs text-slate-500">Separate domains with commas.</p></div>
            </div>
          </details>
          </fieldset>
          {requirementsDirty && <button type="button" className="sp-button" disabled={!!busyMsg} onClick={() => { applyProjectData(project, true); setNotice("Discarded local requirement edits; restored the last loaded saved revision."); }}>Discard requirement edits</button>}
        </div>
      )}

      {/* TAB 2: Live Research & Telemetry */}
      {tab === "research" && (
        <div className="space-y-4">
          <ResearchDepthToggle value={researchDepth} onChange={setResearchDepth} disabled={!canEdit || !!busyMsg} />
          {researchRunId && <div className="sp-callout sp-callout--warn flex flex-wrap items-center justify-between gap-3"><p className="max-w-xl text-sm text-amber-900">Research is saved and can reconnect after a refresh. Cancelling stops further work; provider requests already dispatched may still incur credits.</p><button type="button" className="sp-button bg-white" disabled={cancellingResearch} onClick={async () => {
            setCancellingResearch(true);
            try { await cancelResearch(researchRunId); stream.current?.close(); stream.current = null; setResearchRunId(null); setResearchStartedAt(null); await loadData(); endOperation(); setNotice("Research cancelled. Previously dispatched requests may still incur credits."); }
            catch (failure) { setError(failure instanceof Error ? failure.message : "Could not cancel. The saved run may still be running."); }
            finally { setCancellingResearch(false); }
          }}>{cancellingResearch ? "Cancelling…" : "Cancel research"}</button></div>}
          <TelemetryPanel telemetry={project.telemetry} liveEvents={liveEvents} requirementsCount={project.requirements.length} researchDepth={researchDepth} isRunning={!!researchRunId} runStartedAt={researchStartedAt} />
        </div>
      )}

      {/* TAB 3: Supplier Comparison Matrix & Rejected Drawer */}
      {tab === "compare" && (
        <div className="space-y-4 sp-fade-in">
          <div className="sp-card flex flex-col gap-3 p-3 lg:flex-row lg:items-center lg:justify-between">
            <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filter offers by match gate">
              {([["all", "All offers", activeOffers.length], ["usable", "Usable", matchCounts.usable], ["review", "Needs review", matchCounts.review], ["rejected", "Rejected", matchCounts.rejected]] as const).map(([key, label, count]) =>
                <button key={key} type="button" className="sp-chip" aria-pressed={matrixFilter === key} onClick={() => setMatrixFilter(key)}>
                  {key !== "all" && <span className={`h-2 w-2 rounded-full ${key === "usable" ? "bg-emerald-500" : key === "review" ? "bg-amber-500" : "bg-red-500"}`} aria-hidden="true" />}
                  {label}<span className="sp-chip__count">{count}</span>
                </button>)}
              {dismissedOffersCount > 0 && (
                <button type="button" className="sp-chip" aria-pressed={showDismissed} onClick={() => setShowDismissed(v => !v)}>
                  Removed<span className="sp-chip__count">{dismissedOffersCount}</span>
                </button>
              )}
              {rejectedOffers.length > 0 && canEdit && (
                <button type="button" disabled={!!busyMsg || requirementsDirty} className="sp-chip border-red-200 bg-red-50 text-red-900 hover:bg-red-100" onClick={() => handleClearAllRejected(rejectedOffers.map(o => o.id))}>
                  <Trash2 className="h-3 w-3" aria-hidden="true" />
                  Remove all rejected ({rejectedOffers.length})
                </button>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <label htmlFor="matrix-search" className="sr-only">Search offers</label>
              <div className="relative min-w-0 flex-1 sm:w-64 sm:flex-none">
                <Search className="pointer-events-none absolute left-3 top-1/2 mt-[0.15rem] h-4 w-4 -translate-y-1/2 text-slate-400" aria-hidden="true" />
                <input id="matrix-search" type="search" className="sp-input mt-0 min-h-10 pl-9 text-sm" placeholder="Search supplier, title, item…" value={matrixQuery} onChange={e => setMatrixQuery(e.target.value)} />
              </div>
              <button type="button" className="sp-button sp-button--sm" disabled={!visibleIds.length} onClick={() => setExpandedOffers(allExpanded ? [] : visibleIds)}>
                {allExpanded ? <ChevronsDownUp className="h-3.5 w-3.5" aria-hidden="true" /> : <ChevronsUpDown className="h-3.5 w-3.5" aria-hidden="true" />}{allExpanded ? "Collapse all" : "Expand all"}
              </button>
            </div>
          </div>
          <div tabIndex={0} role="region" aria-label="Supplier comparison matrix" className="sp-table-wrap">
            <table className="sp-table sp-table--dense">
              <thead>
                <tr>
                  <th className="w-10"><span className="sr-only">Details</span></th>
                  <SortHeader label="Supplier & offer" sortKey="supplier" state={matrixSort} />
                  <SortHeader label="Match gate" sortKey="match" state={matrixSort} />
                  <SortHeader label="Gross pack price" sortKey="price" state={matrixSort} align="right" />
                  <th>Pack / MOQ</th>
                  <SortHeader label="Stock" sortKey="stock" state={matrixSort} />
                  <th>GST</th>
                  <SortHeader label="Evidence" sortKey="evidence" state={matrixSort} defaultDir="desc" />
                </tr>
              </thead>
              <tbody>
                {groups.map(({ req, rows }) => [
                  <tr key={`g-${req.id}`} className="sp-group-row"><th colSpan={8} scope="colgroup">
                    <span className="font-semibold">{req.item_name}</span>
                    <span className="ml-2 text-xs font-normal text-slate-500">Qty {req.quantity} {req.unit} · {rows.length} offer{rows.length === 1 ? "" : "s"}{req.allow_equivalents ? " · equivalents allowed" : " · exact only"}</span>
                  </th></tr>,
                  ...rows.flatMap(({ off, match, status, dismissed }) => {
                    const expanded = expandedOffers.includes(off.id);
                    const rowClass = `${dismissed ? "opacity-60" : status === "incompatible" ? "is-rejected" : status === "exact_match" || status === "spec_equivalent" || match?.user_override_approved ? "" : "is-review"} ${expanded ? "is-expanded" : ""}`;
                    const toggle = () => setExpandedOffers(ids => ids.includes(off.id) ? ids.filter(id => id !== off.id) : [...ids, off.id]);
                    const trust = trustByDomain[off.supplier_domain];
                    const shownRating = trust?.place?.rating ?? off.supplier_rating ?? null;
                    const shownReviews = trust?.place?.reviews_count ?? off.supplier_reviews_count ?? null;
                    const shownPhone = trust?.place?.phone ?? off.supplier_phone ?? null;
                    const shownEmail = off.supplier_email ?? null;
                    const row = (
                      <tr key={off.id} className={rowClass}>
                        <td className="pr-0">
                          <button type="button" className="sp-chevron" aria-expanded={expanded} aria-controls={`offer-detail-${off.id}`} aria-label={`${expanded ? "Hide" : "Show"} match details for ${off.supplier_name}`} onClick={toggle}>
                            <ChevronRight className="h-4 w-4" aria-hidden="true" />
                          </button>
                        </td>
                        <td className="min-w-56 max-w-sm">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <a href={off.offer_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 font-semibold text-teal-800 hover:underline">
                              {off.supplier_name}<ExternalLink className="h-3 w-3" aria-hidden="true" /><span className="sr-only">(opens in a new tab)</span>
                            </a>
                            {shownRating != null && (
                              <span className="inline-flex items-center gap-0.5 rounded-full border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-[10px] font-semibold text-amber-900">
                                <Star className="h-2.5 w-2.5 fill-amber-500 text-amber-500" aria-hidden="true" />
                                {shownRating}{shownReviews != null ? ` (${shownReviews})` : ""}
                              </span>
                            )}
                            {trust?.found && (
                              <span className="inline-flex items-center gap-0.5 rounded-full border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-800">
                                <ShieldCheck className="h-2.5 w-2.5" aria-hidden="true" /> Verified Maps
                              </span>
                            )}
                          </div>
                          <span className={`mt-0.5 block text-xs ${status === "incompatible" || dismissed ? "text-slate-500 line-through decoration-red-400/70" : "text-slate-600"}`}>{off.raw_title}</span>
                          {(off.seller_name || shownPhone || shownEmail) && (
                            <span className="mt-0.5 block text-[11px] text-slate-500">
                              {[off.seller_name ? `Seller: ${off.seller_name}` : null, shownPhone, shownEmail].filter(Boolean).join(" · ")}
                            </span>
                          )}
                        </td>
                        <td className="min-w-44">
                          <MatchStatusBadge status={status} approved={(status === "potential_alternative" || status === "insufficient_evidence") && !!match?.user_override_approved} />
                          {!!match?.conflicting_attributes.length && !expanded && <p className={`mt-1 text-[11px] ${match.conflicting_attributes.some(a => a.severity === "hard") ? "text-red-800" : "text-amber-900"}`}><span className="font-semibold">{match.conflicting_attributes[0].attr.replaceAll("_", " ")}</span>: {formatAttr(match.conflicting_attributes[0].found)} <span className="text-slate-500">≠ {formatAttr(match.conflicting_attributes[0].required)}</span>{match.conflicting_attributes.length > 1 && <span className="text-slate-500"> +{match.conflicting_attributes.length - 1}</span>}</p>}
                          <div className="mt-1.5 flex flex-wrap gap-1.5">
                            {(status === "potential_alternative" || status === "insufficient_evidence") && !match?.user_override_approved && !dismissed && (
                              <button type="button" onClick={() => handleOverrideAlternative(off.id, status === "insufficient_evidence" ? "Buyer verified listing specs" : "Approved by buyer in matrix")} disabled={!canEdit || !!busyMsg} className="sp-button sp-button--sm">
                                {status === "insufficient_evidence" ? "Approve offer" : "Approve variant"}
                              </button>
                            )}
                            {status === "incompatible" && !dismissed && canEdit && (
                              <button type="button" onClick={() => handleDismissOffer(off.id, true)} disabled={!!busyMsg} className="sp-button sp-button--sm border-red-200 bg-white text-red-700 hover:bg-red-50" title="Remove hard rejected offer from comparison">
                                <Trash2 className="h-3 w-3" aria-hidden="true" /> Remove
                              </button>
                            )}
                            {dismissed && canEdit && (
                              <button type="button" onClick={() => handleDismissOffer(off.id, false)} disabled={!!busyMsg} className="sp-button sp-button--sm">
                                <RotateCcw className="h-3 w-3" aria-hidden="true" /> Restore
                              </button>
                            )}
                          </div>
                        </td>
                        <td className={`num font-semibold ${status === "incompatible" ? "text-slate-500" : "text-slate-900"}`}>{formatINR(off.gross_unit_pack_price_paise ?? off.unit_pack_price_paise)}</td>
                        <td className="whitespace-nowrap text-xs">{off.pack_size} u/pack<span className="text-slate-400"> · </span>MOQ {off.moq_packs}</td>
                        <td><StockBadge status={off.stock_status} /></td>
                        <td className="whitespace-nowrap text-xs">{off.tax_inclusive === true ? "Incl. GST" : off.tax_inclusive === false ? "Excl. GST" : <span className="text-amber-900">Unknown</span>}</td>
                        <td>
                          <button type="button" onClick={() => setEvidenceModal({ offer: off, match: match || null })} className="sp-button sp-button--sm whitespace-nowrap">
                            Inspect <span className="tabular-nums text-slate-500">({off.evidence.length})</span>
                          </button>
                        </td>
                      </tr>
                    );
                    if (!expanded) return [row];
                    return [row, (
                      <tr key={`${off.id}-detail`} id={`offer-detail-${off.id}`} className="sp-detail-row">
                        <td colSpan={8}>
                          <div className="grid gap-4 sp-fade-in md:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
                            <div>
                              <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Specification check</p>
                              <p className="mt-1 text-sm text-slate-700">{match?.decision_reason ?? "Not classified yet."}</p>
                              {match && (match.conflicting_attributes.length + match.matching_attributes.length > 0) && <table className="mt-2 w-full max-w-lg text-xs">
                                <thead><tr className="text-left text-[11px] uppercase tracking-wide text-slate-500"><th className="pb-1 pr-3 font-semibold">Attribute</th><th className="pb-1 pr-3 font-semibold">Required</th><th className="pb-1 pr-3 font-semibold">Found</th><th className="pb-1 font-semibold"><span className="sr-only">Result</span></th></tr></thead>
                                <tbody>
                                  {match.conflicting_attributes.map(attr => <tr key={"c" + attr.attr} className="border-t border-slate-200"><td className="py-1.5 pr-3 font-semibold">{attr.attr.replaceAll("_", " ")}</td><td className="py-1.5 pr-3">{formatAttr(attr.required)}</td><td className="py-1.5 pr-3 font-semibold text-red-700">{formatAttr(attr.found)}</td><td className="py-1.5"><span className={`sp-pill ${attr.severity === "hard" ? "sp-pill--danger" : "sp-pill--warn"}`}>{attr.severity === "hard" ? "Hard" : "Soft"}</span></td></tr>)}
                                  {match.matching_attributes.map(attr => <tr key={"m" + attr.attr} className="border-t border-slate-200"><td className="py-1.5 pr-3 font-semibold">{attr.attr.replaceAll("_", " ")}</td><td className="py-1.5 pr-3">{formatAttr(attr.required)}</td><td className="py-1.5 pr-3 text-emerald-800">{formatAttr(attr.found)}</td><td className="py-1.5"><span className="sp-pill sp-pill--ok">Match</span></td></tr>)}
                                </tbody>
                              </table>}
                              {!!match?.missing_attributes.length && <p className="mt-2 text-xs text-amber-900">Missing on listing: {match.missing_attributes.join(", ")}</p>}
                            </div>
                            <div>
                              <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Field evidence</p>
                              {off.evidence.length ? <div className="mt-2 flex flex-wrap gap-1.5">{off.evidence.map((ev, i) => {
                                const ok = ev.verification_status === "confirmed" || ev.verification_status === "corroborated";
                                return <button key={i} type="button" onClick={() => setEvidenceModal({ offer: off, match: match ?? null, field: ev.field_name })}
                                  className={`sp-chip ${ok ? "border-emerald-200 bg-emerald-50 text-emerald-900" : ev.verification_status === "conflicting" ? "border-red-200 bg-red-50 text-red-900" : "border-amber-200 bg-amber-50 text-amber-900"}`}>
                                  {ev.field_name.replaceAll("_", " ")}<span className="font-normal opacity-75">{ev.verification_status}</span>
                                </button>;
                              })}</div> : <p className="mt-1 text-xs text-amber-900">No field evidence recorded.</p>}
                              <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1 text-xs">
                                <dt className="text-slate-500">Delivery estimate</dt><dd>{off.estimated_delivery_days == null ? "Unknown" : `${off.estimated_delivery_days} days`}</dd>
                                <dt className="text-slate-500">Base shipping</dt><dd className="tabular-nums">{formatINR(off.base_shipping_paise)}</dd>
                                <dt className="text-slate-500">Free shipping from</dt><dd className="tabular-nums">{formatINR(off.free_shipping_threshold_paise)}</dd>
                                <dt className="text-slate-500">GST invoice</dt><dd>{off.gst_invoice_supported == null ? "Unknown" : off.gst_invoice_supported ? "Supported" : "Not supported"}</dd>
                              </dl>

                              {/* Seller Trust, Reviews & Direct Outreach */}
                              <div className="mt-4 rounded-xl border border-slate-200 bg-white p-3">
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                  <p className="text-xs font-semibold uppercase tracking-wide text-slate-600">Seller Trust, Reviews &amp; Contact</p>
                                  <button type="button" disabled={trustBusyDomain === off.supplier_domain} onClick={() => handleVerifySellerTrust(off.seller_name && !off.seller_name.endsWith("Seller") ? off.seller_name : off.supplier_name, off.supplier_domain)} className="sp-button sp-button--sm">
                                    <ShieldCheck className="h-3.5 w-3.5 text-teal-700" aria-hidden="true" />
                                    {trustBusyDomain === off.supplier_domain ? "Checking Maps…" : trust ? "Refresh Maps Trust" : "Verify Seller (up to 20 cr)"}
                                  </button>
                                </div>
                                <div className="mt-2 space-y-1 text-xs text-slate-700">
                                  <p>Supplier type: <span className="font-semibold capitalize">{off.supplier_type.replaceAll("_", " ")}</span>{shownRating != null ? ` · ★ ${shownRating}${shownReviews != null ? ` (${shownReviews} reviews)` : ""}` : ""}</p>
                                  {(shownPhone || shownEmail || off.contact_url) && (
                                    <p className="flex flex-wrap items-center gap-x-3 gap-y-1">
                                      {shownPhone && <span className="inline-flex items-center gap-1"><Phone className="h-3 w-3 text-slate-500" aria-hidden="true" />{shownPhone}</span>}
                                      {shownEmail && <span>{shownEmail}</span>}
                                      {off.contact_url && <a href={off.contact_url} target="_blank" rel="noopener noreferrer" className="font-semibold text-teal-800 hover:underline">Contact page</a>}
                                    </p>
                                  )}
                                  {trust?.found && trust.place?.address && (
                                    <p className="text-[11px] text-slate-500">{trust.place.address}{trust.place.open_state ? ` · ${trust.place.open_state}` : ""}</p>
                                  )}
                                  {trust?.reviews?.slice(0, 2).map((rev, idx) => (
                                    <div key={idx} className="mt-1.5 rounded-lg bg-slate-50 p-2 text-[11px]">
                                      <span className="font-semibold">{rev.author}</span>{rev.rating != null ? ` · ★ ${rev.rating}` : ""}{rev.date ? ` (${rev.date})` : ""}
                                      {rev.snippet && <p className="mt-0.5 text-slate-600">{rev.snippet}</p>}
                                    </div>
                                  ))}
                                </div>
                                {(() => {
                                  const msgBody = `Hello ${off.supplier_name} team,\n\nWe are requesting a formal GST quotation for:\n- Item: ${req.quantity} x ${req.item_name}\n- Listing ref: ${off.raw_title} (${off.offer_url})\n\nPlease confirm current unit price, GST rate, stock availability, shipping charges${project.constraints.delivery_pincode ? ` to pincode ${project.constraints.delivery_pincode}` : ""}, and dispatch lead time.`;
                                  const waDigits = (shownPhone || "").replace(/\D/g, "");
                                  const waNumber = waDigits.length === 10 ? `91${waDigits}` : waDigits;
                                  const waUrl = waNumber.length >= 10 ? `https://wa.me/${waNumber}?text=${encodeURIComponent(msgBody)}` : `https://wa.me/?text=${encodeURIComponent(msgBody)}`;
                                  const mailUrl = `mailto:${encodeURIComponent(shownEmail || "")}?subject=${encodeURIComponent(`RFQ: ${req.quantity} x ${req.item_name}`)}&body=${encodeURIComponent(msgBody)}`;
                                  return (
                                    <div className="mt-2.5 flex flex-wrap gap-2">
                                      <a href={waUrl} target="_blank" rel="noopener noreferrer" className="sp-button sp-button--sm border-emerald-200 bg-emerald-50 text-emerald-900 hover:bg-emerald-100">
                                        <MessageCircle className="h-3.5 w-3.5" aria-hidden="true" /> WhatsApp inquiry
                                      </a>
                                      <a href={mailUrl} className="sp-button sp-button--sm">
                                        <Mail className="h-3.5 w-3.5" aria-hidden="true" /> Email inquiry
                                      </a>
                                    </div>
                                  );
                                })()}
                              </div>
                            </div>
                          </div>
                        </td>
                      </tr>
                    )];
                  }),
                ])}
                {groups.length === 0 && <tr><td colSpan={8} className="py-10 text-center text-sm text-slate-500">
                  {allOffers.length === 0 ? "No supplier offers yet. Save requirements and run live research to populate this matrix." : <>No offers match these filters. <button type="button" className="font-semibold text-teal-800 underline" onClick={() => { setMatrixFilter("all"); setMatrixQuery(""); }}>Clear filters</button></>}
                </td></tr>}
              </tbody>
            </table>
          </div>

          {rejectedOffers.length > 0 && (
            <section aria-labelledby="rejection-report-title" className="rounded-2xl border border-red-200 bg-gradient-to-b from-red-50/80 to-white p-4 sm:p-5">
              <h2 id="rejection-report-title" className="flex items-center gap-2 text-sm font-bold text-red-900">
                <ShieldAlert className="h-4 w-4 text-red-600" aria-hidden="true" />
                Explainable rejection report
                <span className="sp-pill sp-pill--danger tabular-nums">{rejectedOffers.length} blocked</span>
              </h2>
              <p className="mt-1 text-xs text-red-900/80">Hard specification conflicts. These offers are excluded from every plan, even when cheaper.</p>
              <div className="mt-3 grid gap-3 md:grid-cols-2">
                {rejectedOffers.map((off) => {
                  const m = project.matches_by_offer[off.id];
                  const req = project.requirements.find(r => r.id === off.requirement_id);
                  return (
                    <article key={off.id} className="sp-lift rounded-xl border border-red-200 bg-white p-4 text-sm shadow-[var(--shadow-card)]">
                      <div className="flex items-start justify-between gap-3">
                        <div className="min-w-0">
                          <p className="text-xs font-medium text-slate-500">{req?.item_name ?? "Requirement"} · {off.supplier_name}</p>
                          <h3 className="mt-0.5 font-semibold leading-snug text-slate-900">{off.raw_title}</h3>
                        </div>
                        <span className="shrink-0 text-sm font-semibold tabular-nums text-slate-500 line-through decoration-red-400/70">{formatINR(off.gross_unit_pack_price_paise ?? off.unit_pack_price_paise)}</span>
                      </div>
                      {!!m?.conflicting_attributes.length && <table className="mt-3 w-full text-xs">
                        <thead><tr className="text-left text-[11px] uppercase tracking-wide text-slate-500"><th className="pb-1 font-semibold">Attribute</th><th className="pb-1 font-semibold">Required</th><th className="pb-1 font-semibold">Found</th></tr></thead>
                        <tbody>{m.conflicting_attributes.map(attr => <tr key={attr.attr} className="border-t border-red-100"><td className="py-1.5 pr-2 font-semibold text-slate-800">{attr.attr.replaceAll("_", " ")}{attr.severity === "hard" && <span className="ml-1 text-[10px] font-bold uppercase text-red-700">hard</span>}</td><td className="py-1.5 pr-2 text-teal-800">{formatAttr(attr.required)}</td><td className="py-1.5 font-semibold text-red-700">{formatAttr(attr.found)}</td></tr>)}</tbody>
                      </table>}
                      <p className="mt-2 text-xs text-red-800">{m?.decision_reason}</p>
                      <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
                        <button type="button" className="min-h-11 text-xs font-semibold text-teal-800 underline underline-offset-2" onClick={() => setEvidenceModal({ offer: off, match: m ?? null, field: "specifications" })}>Inspect specification evidence</button>
                        {canEdit && (
                          <button type="button" disabled={!!busyMsg} onClick={() => handleDismissOffer(off.id, true)} className="sp-button sp-button--sm border-red-200 bg-white text-red-700 hover:bg-red-50">
                            <Trash2 className="h-3 w-3" aria-hidden="true" /> Remove
                          </button>
                        )}
                      </div>
                    </article>
                  );
                })}
              </div>
            </section>
          )}
        </div>
      )}

      {/* TAB 4: Optimiser & Pareto Explorer */}
      {tab === "optimise" && (
        <div className="space-y-5">
          <StrategySliders
            initialWeights={pendingWeights ?? project.optimisation?.applied_weights}
            disabled={!canEdit || !!busyMsg && priorityPhase !== "debouncing" || requirementsDirty || draftsDirty || !project.optimisation?.plans.length}
            disabledReason={
              !project.optimisation?.plans.length
                ? "No feasible plan yet — review offers or relax constraints below to enable priority tuning."
                : requirementsDirty || draftsDirty
                ? "Save your requirement or draft edits before tuning priorities."
                : busyMsg || undefined
            }
            onRun={queuePriorityUpdate}
          />
          {!project.optimisation ? (
            <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center">
              <Sliders className="mx-auto h-6 w-6 text-slate-400" aria-hidden="true" />
              <p className="mt-2 font-semibold text-slate-900">{allOffers.length ? "Offers are ready for planning" : "No purchasing plans yet"}</p>
              <p className="mt-1 text-sm text-slate-600">{allOffers.length ? "Generate plans for the latest saved requirements and offer decisions using existing data. No additional scraping credits are needed." : "Run live research to discover supplier offers and automatically generate purchasing plans."}</p>
              {allOffers.length > 0 && canEdit && <button type="button" className="sp-button mt-4 bg-teal-700 text-white" disabled={!!busyMsg || requirementsDirty || draftsDirty} onClick={() => handleReoptimise()}>Recalculate plans from {allOffers.length} saved offers</button>}
            </div>
          ) : (
            <>
              {project.optimisation.plans.length === 0 && <p role="status" className="sp-callout sp-callout--warn">Planning ran, but no purchasing plan meets the current requirements and constraints. Review the diagnosis and pending offers below.</p>}
              {project.optimisation.infeasibility_diagnosis && (
                <div className="sp-callout sp-callout--danger">
                  <p className="font-bold">Infeasibility diagnosis</p>
                  <ul className="mt-2 list-disc space-y-1 pl-5">
                    {project.optimisation.infeasibility_diagnosis.reasons.map((r, i) => <li key={i}>{r}</li>)}
                  </ul>
                  {!!project.optimisation.infeasibility_diagnosis.suggested_relaxations.length && <p className="mt-2 text-xs">Suggested relaxations: {project.optimisation.infeasibility_diagnosis.suggested_relaxations.join(" · ")}</p>}
                  {canEdit && (
                    <div className="mt-3 flex flex-wrap gap-2">
                      {project.constraints.delivery_deadline_days != null && (
                        <button type="button" disabled={!!busyMsg || requirementsDirty || draftsDirty} onClick={handleRelaxDeliveryDeadline} className="sp-button sp-button--sm bg-white text-red-900 hover:bg-red-50">
                          Remove {project.constraints.delivery_deadline_days}-day deadline &amp; Re-solve
                        </button>
                      )}
                      {matchCounts.review > 0 && (
                        <button type="button" onClick={() => { setMatrixFilter("review"); setTab("compare"); }} className="sp-button sp-button--sm bg-white">
                          Review {matchCounts.review} pending offer{matchCounts.review === 1 ? "" : "s"}
                        </button>
                      )}
                    </div>
                  )}
                </div>
              )}

              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-sm text-slate-600"><strong className="font-semibold text-slate-900 tabular-nums">{project.optimisation.plans.length}</strong> strategies · solver {project.optimisation.solver_status} in <span className="tabular-nums">{project.optimisation.duration_ms}</span> ms</p>
                <div className="sp-segment" role="group" aria-label="Strategy view">
                  <button type="button" aria-pressed={planView === "cards"} onClick={() => setPlanView("cards")} className="inline-flex items-center gap-1.5"><LayoutGrid className="h-3.5 w-3.5" aria-hidden="true" />Cards</button>
                  <button type="button" aria-pressed={planView === "table"} onClick={() => setPlanView("table")} className="inline-flex items-center gap-1.5"><Rows3 className="h-3.5 w-3.5" aria-hidden="true" />Side by side</button>
                </div>
              </div>

              {planView === "table" && <div tabIndex={0} role="region" aria-label="Strategies side by side" className="sp-table-wrap sp-fade-in">
                  <table className="sp-table sp-table--dense">
                    <thead><tr><th>Metric</th>{comparePlans.map(p => <th key={p.id} className="num !whitespace-normal">
                      <button type="button" onClick={() => selectPlan(p.id)} aria-pressed={p.id === activePlan?.id} className={`sp-sort ml-auto ${p.id === activePlan?.id ? "is-active" : ""}`}><span className="whitespace-normal text-right">{p.label.replace(/ (Complete Order|Procurement|Delivery)$/, "")}</span>{isRecommendedPlan(p) && <span className="sp-pill sp-pill--brand normal-case tracking-normal">Rec.</span>}</button>
                    </th>)}</tr></thead>
                    <tbody>
                      {planMetricRows.map(row => <tr key={row.label}><th scope="row" className="!normal-case !tracking-normal text-sm font-medium text-slate-700">{row.label}</th>{row.cells.map((cell, i) => <td key={comparePlans[i].id} className={`num ${comparePlans[i].id === activePlan?.id ? "bg-teal-50/60" : ""}`}><span className={cell.best ? "sp-best" : ""}>{cell.text}</span></td>)}</tr>)}
                      <tr><th scope="row" className="!normal-case !tracking-normal text-sm font-medium text-slate-700">Readiness</th>{comparePlans.map(p => <td key={p.id} className={`num ${p.id === activePlan?.id ? "bg-teal-50/60" : ""}`}>{p.decision_readiness ? <ReadinessBadge readiness={p.decision_readiness} /> : "Unknown"}</td>)}</tr>
                    </tbody>
                  </table>
                </div>}

              {/* Strategy cards */}
              {planView === "cards" && <div role="group" aria-label="Purchasing strategies" className="grid gap-3 sp-fade-in sm:grid-cols-2 xl:grid-cols-3">
                {project.optimisation.plans.map((p) => {
                  const isSelected = p.id === activePlan?.id;
                  const savingsVsNaive =
                    project.optimisation?.naive_baseline_paise &&
                    project.optimisation.naive_baseline_paise > p.total_known_cost_paise
                      ? project.optimisation.naive_baseline_paise - p.total_known_cost_paise
                      : 0;
                  const planCoverage = evidenceCoverage(p.evidence_confirmed_ratio);
                  return (
                    <button key={p.id} type="button" aria-pressed={isSelected} onClick={() => selectPlan(p.id)}
                      className={`group sp-lift relative rounded-xl border bg-white p-4 text-left ${isSelected ? "border-teal-600 ring-2 ring-teal-600/25 shadow-[var(--shadow-raised)]" : "border-slate-200 shadow-[var(--shadow-card)] hover:border-slate-300 hover:shadow-[var(--shadow-raised)]"}`}>
                      <div className="flex items-start justify-between gap-2">
                        <span className="flex items-center gap-2 text-sm font-semibold text-slate-900">
                          <span aria-hidden="true" className={`grid h-4 w-4 shrink-0 place-items-center rounded-full border ${isSelected ? "border-teal-700 bg-teal-700" : "border-slate-300 bg-white"}`}>{isSelected && <span className="h-1.5 w-1.5 rounded-full bg-white" />}</span>
                          {p.label}
                        </span>
                        {isRecommendedPlan(p) && <span className="sp-pill sp-pill--brand shrink-0">Recommended</span>}
                      </div>
                      <p className="mt-3 text-2xl font-bold tracking-tight tabular-nums text-slate-950">{formatINR(p.total_known_cost_paise)}</p>
                      <dl className="mt-2 grid grid-cols-3 gap-2 border-t border-slate-100 pt-2 text-xs">
                        <div><dt className="text-slate-500">Suppliers</dt><dd className="font-semibold tabular-nums text-slate-800">{p.supplier_count}</dd></div>
                        <div><dt className="text-slate-500">Shipping</dt><dd className="font-semibold tabular-nums text-slate-800">{hasUnknownShipping(p) ? "Unknown · confirm" : formatINR(p.total_shipping_paise)}</dd></div>
                        <div><dt className="text-slate-500">Evidence</dt><dd className={`font-semibold tabular-nums ${planCoverage != null && planCoverage >= 80 ? "text-teal-800" : "text-amber-800"}`}>{planCoverage == null ? "Unknown" : `${planCoverage.toFixed(0)}%`}</dd></div>
                      </dl>
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {p.decision_readiness && <ReadinessBadge readiness={p.decision_readiness} />}
                        {p.uncovered_requirement_ids.length > 0 && <span className="sp-pill sp-pill--warn">{p.uncovered_requirement_ids.length} uncovered</span>}
                        {p.unverified_charge_flags.length > 0 && <span className="sp-pill sp-pill--warn tabular-nums">{p.unverified_charge_flags.length} unverified</span>}
                      </div>
                      {savingsVsNaive > 0 && <p className="mt-2 text-xs font-semibold text-emerald-800">Saves {formatINR(savingsVsNaive)} vs. naive lowest unit price</p>}
                    </button>
                  );
                })}
              </div>}

              {project.optimisation.plans.length > 0 && <ParetoChart
                plans={project.optimisation.plans}
                naiveBaselinePaise={project.optimisation.naive_baseline_paise}
                naiveDetails={project.optimisation.naive_baseline_details}
                onSelectPlan={selectPlan}
                selectedPlanId={activePlan?.id ?? null}
              />}

              {activePlan && (
                <section aria-labelledby="carts-title" className="space-y-3">
                  <div className="flex flex-wrap items-end justify-between gap-3">
                    <div><h3 id="carts-title" className="text-base font-bold text-slate-900">Supplier carts · {activePlan.label}</h3><p className="text-xs text-slate-500">Known totals only. Unknown shipping is shown as unknown, never as zero.</p></div>
                    <ProofPackButton lineCount={activePlan.line_items.length} onCapture={handleCaptureProofPack} busy={proofBusy} disabled={!canEdit || !!busyMsg || requirementsDirty || draftsDirty} />
                  </div>
                  <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                    {activePlan.supplier_summaries.map((sup) => (
                      <article key={sup.supplier_domain} className="sp-card flex flex-col p-4">
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0"><h4 className="truncate font-semibold text-slate-900">{sup.supplier_name}</h4><p className="truncate text-xs text-slate-500">{sup.supplier_domain}</p></div>
                          <span className="sp-pill sp-pill--neutral shrink-0 tabular-nums">{sup.item_count} items</span>
                        </div>
                        <p className="mt-3 text-xl font-bold tracking-tight tabular-nums text-slate-950">{formatINR(sup.supplier_total_paise)}</p>
                        <dl className="mt-1 space-y-0.5 text-xs">
                          <div className="flex justify-between"><dt className="text-slate-500">Items</dt><dd className="tabular-nums">{formatINR(sup.items_subtotal_paise)}</dd></div>
                          <div className="flex justify-between"><dt className="text-slate-500">Shipping</dt><dd className={sup.shipping_unknown ? "font-semibold text-amber-800" : "tabular-nums"}>{sup.shipping_unknown ? "Unknown · confirm" : formatINR(sup.shipping_paise)}</dd></div>
                        </dl>
                        <div className="mt-auto grid gap-2 pt-3 no-print">
                          <button type="button" className="sp-button sp-button--sm w-full" disabled={!!busyMsg || requirementsDirty || draftsDirty} onClick={async () => {
                            const lines = activePlan.line_items.filter(line => line.supplier_domain === sup.supplier_domain);
                            const checklist = [sup.supplier_name + " — PO checklist", `Project revision: ${project.input_revision ?? "Legacy"} · Plan: ${activePlan.id}`, `Decision: ${activePlan.decision_readiness ?? "Requires refreshed verification"}`, ...lines.map(line => `[ ] ${line.item_name}: ${line.packs_to_buy} packs × ${line.pack_size} ${line.required_unit ?? "pcs"} · ${formatINR(line.line_subtotal_paise)} · ${line.offer_url}`), `Shipping: ${sup.shipping_unknown ? "Unknown — confirm with supplier" : formatINR(sup.shipping_paise)}`, `Known order total: ${formatINR(sup.supplier_total_paise)}`, ...activePlan.unverified_charge_flags];
                            try { await navigator.clipboard.writeText(checklist.join("\n")); setNotice(`Copied ${sup.supplier_name} PO checklist.`); }
                            catch { setError("Clipboard unavailable. Use Export CSV to copy the supplier allocation."); }
                          }}>Copy cart / PO checklist</button>
                          <button type="button" className="sp-button sp-button--sm w-full" disabled={!!busyMsg || requirementsDirty || draftsDirty} onClick={() => handleDraftAction("rfq", sup.supplier_domain)}>Prepare supplier RFQ</button>
                          {(() => {
                            const lines = activePlan.line_items.filter(line => line.supplier_domain === sup.supplier_domain);
                            const supOff = allOffers.find(o => o.supplier_domain === sup.supplier_domain);
                            const supTrust = trustByDomain[sup.supplier_domain];
                            const supPhone = supTrust?.place?.phone ?? supOff?.supplier_phone ?? "";
                            const supEmail = supOff?.supplier_email ?? "";
                            const digits = supPhone.replace(/\D/g, "");
                            const waNum = digits.length === 10 ? `91${digits}` : digits;
                            const rfqBody = [
                              `Hello ${sup.supplier_name} Sales Team,`,
                              "",
                              `We would like to confirm stock, GST invoice, and dispatch lead time for:`,
                              ...lines.map(l => `- ${l.packs_to_buy} x ${l.pack_size} ${l.required_unit ?? "pcs"} ${l.item_name} (${formatINR(l.line_subtotal_paise)})`),
                              "",
                              `Known total: ${formatINR(sup.supplier_total_paise)}${project.constraints.delivery_pincode ? ` · Delivery pincode: ${project.constraints.delivery_pincode}` : ""}`,
                              `Ref: ${project.title}`,
                            ].join("\n");
                            const waHref = waNum.length >= 10
                              ? `https://wa.me/${waNum}?text=${encodeURIComponent(rfqBody)}`
                              : `https://wa.me/?text=${encodeURIComponent(rfqBody)}`;
                            const mailHref = `mailto:${encodeURIComponent(supEmail)}?subject=${encodeURIComponent(`RFQ: ${project.title} (${lines.length} items)`)}&body=${encodeURIComponent(rfqBody)}`;
                            return (
                              <div className="grid grid-cols-2 gap-2">
                                <a href={waHref} target="_blank" rel="noopener noreferrer" className="sp-button sp-button--sm border-emerald-200 bg-emerald-50 text-emerald-900 hover:bg-emerald-100">
                                  <MessageCircle className="h-3.5 w-3.5" aria-hidden="true" /> WhatsApp
                                </a>
                                <a href={mailHref} className="sp-button sp-button--sm bg-white">
                                  <Mail className="h-3.5 w-3.5" aria-hidden="true" /> Email
                                </a>
                              </div>
                            );
                          })()}
                        </div>
                      </article>
                    ))}
                  </div>

                  <div tabIndex={0} role="region" aria-label="Selected plan allocation" className="sp-table-wrap">
                    <table className="sp-table sp-table--dense">
                      <thead>
                        <tr>
                          <SortHeader label="Item" sortKey="item" state={allocationSort} />
                          <SortHeader label="Selected supplier" sortKey="supplier" state={allocationSort} />
                          <SortHeader label="Required" sortKey="required" state={allocationSort} align="right" />
                          <th>Packs to buy</th>
                          <SortHeader label="Subtotal" sortKey="subtotal" state={allocationSort} align="right" defaultDir="desc" />
                          <th>Source</th>
                        </tr>
                      </thead>
                      <tbody>
                        {[...activePlan.line_items].sort((a, b) => compareValues(
                          allocationSort.key === "item" ? a.item_name : allocationSort.key === "supplier" ? a.supplier_name : allocationSort.key === "required" ? a.required_quantity : a.line_subtotal_paise,
                          allocationSort.key === "item" ? b.item_name : allocationSort.key === "supplier" ? b.supplier_name : allocationSort.key === "required" ? b.required_quantity : b.line_subtotal_paise,
                          allocationSort.dir)).map((li) => (
                          <tr key={`${li.requirement_id}-${li.offer_id}`} className={li.evidence_warnings.length ? "is-review" : ""}>
                            <td className="font-semibold text-slate-900">{li.item_name}{li.evidence_warnings.length > 0 && <span className="mt-0.5 block text-[11px] font-medium text-amber-800">{li.evidence_warnings.length} evidence warning{li.evidence_warnings.length === 1 ? "" : "s"}</span>}</td>
                            <td>{li.supplier_name}</td>
                            <td className="num">{li.required_quantity} {li.required_unit ?? "pcs"}</td>
                            <td className="whitespace-nowrap">
                              {li.packs_to_buy} &times; {li.pack_size} {li.required_unit ?? "pcs"}
                              {li.excess_units > 0 && <span className="sp-pill sp-pill--warn ml-1.5">+{li.excess_units} excess</span>}
                            </td>
                            <td className="num font-semibold">{formatINR(li.line_subtotal_paise)}</td>
                            <td>
                              <a href={li.offer_url} target="_blank" rel="noopener noreferrer" className="inline-flex min-h-11 items-center gap-1 text-xs font-semibold text-teal-800 hover:underline">
                                Source <ExternalLink className="h-3 w-3" aria-hidden="true" /><span className="sr-only">(opens in a new tab)</span>
                              </a>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </section>
              )}
              <PlanHistory projectId={projectId} />
              <SourceHistory projectId={projectId} requirements={project.requirements} />
            </>
          )}
        </div>
      )}

      {/* TAB 5: Quotation Audit */}
      {tab === "audit" && (
        <div className="space-y-5">
          {!project.quotation ? (
            <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center">
              <FileText className="mx-auto h-6 w-6 text-slate-400" aria-hidden="true" />
              <p className="mt-2 font-semibold text-slate-900">No supplier quotation attached</p>
              <p className="mt-1 text-sm text-slate-600">Upload one from New request → Check a quotation.</p>
              <Link href="/projects/new?mode=quotation" className="sp-button mt-4">Check a quotation</Link>
            </div>
          ) : (
            <>
              <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                <div className="sp-card p-4"><p className="sp-kpi-label">Supplier</p><p className="mt-1 truncate font-semibold text-slate-900">{project.quotation.supplier_name_raw || "Unknown"}</p>{project.quotation.quote_number && <p className="text-xs text-slate-500">Quote {project.quotation.quote_number}</p>}</div>
                <div className="sp-card p-4"><p className="sp-kpi-label">Printed total</p><p className="mt-1 text-xl font-bold tabular-nums text-slate-900">{formatINR(project.quotation.declared_total_paise)}</p></div>
                <div className="sp-card p-4"><p className="sp-kpi-label">Deterministic recomputed total</p><p className="mt-1 text-xl font-bold tabular-nums text-teal-800">{formatINR(project.quotation.computed_total_paise)}</p></div>
                <div className={`rounded-[var(--radius-card)] border p-4 ${project.quotation.arithmetic_discrepancy_paise !== 0 ? "border-red-200 bg-red-50" : "border-emerald-200 bg-emerald-50"}`}>
                  <p className="sp-kpi-label">Arithmetic discrepancy</p>
                  <p className={`mt-1 text-xl font-bold tabular-nums ${project.quotation.arithmetic_discrepancy_paise !== 0 ? "text-red-700" : "text-emerald-800"}`}>{formatINR(project.quotation.arithmetic_discrepancy_paise)}</p>
                  <p className="text-xs text-slate-600">{project.quotation.arithmetic_discrepancy_paise !== 0 ? "Printed and recomputed totals differ" : "Printed arithmetic checks out"}</p>
                </div>
              </div>
              {(project.quotation.duplicate_lines.length > 0 || project.quotation.missing_spec_lines.length > 0) && <div className="flex flex-wrap gap-2">
                {project.quotation.duplicate_lines.length > 0 && <span className="sp-pill sp-pill--warn">{project.quotation.duplicate_lines.length} duplicate line{project.quotation.duplicate_lines.length === 1 ? "" : "s"}</span>}
                {project.quotation.missing_spec_lines.length > 0 && <span className="sp-pill sp-pill--warn">Missing specs on line {project.quotation.missing_spec_lines.join(", ")}</span>}
                {project.quotation.redacted_before_llm && <span className="sp-pill sp-pill--brand">PII redacted before AI parsing</span>}
              </div>}

              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filter quotation lines">
                  {["all", ...Array.from(new Set(project.quotation.lines.map(l => l.audit_classification)))].map(key => {
                    const count = key === "all" ? project.quotation!.lines.length : project.quotation!.lines.filter(l => l.audit_classification === key).length;
                    return <button key={key} type="button" className="sp-chip" aria-pressed={auditFilter === key} onClick={() => setAuditFilter(key)}>{key === "all" ? "All lines" : key.replaceAll("_", " ")}<span className="sp-chip__count">{count}</span></button>;
                  })}
                </div>
                <MarketBenchmarkButton lineCount={project.quotation.lines.length} onBenchmark={() => handleSaveRequirementsAndResearch(true)} busy={!!researchRunId} disabled={!canEdit || !!busyMsg || draftsDirty} />
              </div>

              <div tabIndex={0} role="region" aria-label="Quotation line audit" className="sp-table-wrap">
                <table className="sp-table sp-table--dense">
                  <thead>
                    <tr>
                      <SortHeader label="#" sortKey="line" state={auditSort} align="right" />
                      <SortHeader label="Description" sortKey="description" state={auditSort} />
                      <th className="num">Qty</th>
                      <SortHeader label="Quoted unit" sortKey="quoted" state={auditSort} align="right" defaultDir="desc" />
                      <th className="num">Printed line</th>
                      <SortHeader label="Computed line" sortKey="computed" state={auditSort} align="right" defaultDir="desc" />
                      <th className="num">Market benchmark</th>
                      <th>Classification &amp; audit notes</th>
                    </tr>
                  </thead>
                  <tbody>
                    {project.quotation.lines.filter(ln => auditFilter === "all" || ln.audit_classification === auditFilter).sort((a, b) => {
                      const v = (ln: typeof a) => auditSort.key === "line" ? ln.line_no : auditSort.key === "description" ? ln.raw_description : auditSort.key === "quoted" ? ln.quoted_unit_price_paise : ln.computed_line_total_paise;
                      return compareValues(v(a), v(b), auditSort.dir);
                    }).map((ln) => {
                      const mismatch = ln.declared_line_total_paise != null && ln.declared_line_total_paise !== ln.computed_line_total_paise;
                      return <tr key={ln.line_no} className={ln.audit_classification === "verified_discrepancy" || ln.audit_classification === "non_equivalent" ? "is-rejected" : ln.audit_classification === "reasonable" ? "" : "is-review"}>
                        <td className="num text-slate-500">{ln.line_no}</td>
                        <td className="min-w-48 font-semibold text-slate-900">{ln.raw_description}{ln.extracted_mpn && <span className="mt-0.5 block font-mono text-[11px] font-normal text-slate-500">{ln.extracted_mpn}</span>}</td>
                        <td className="num">{ln.quantity}</td>
                        <td className="num">{formatINR(ln.quoted_unit_price_paise)}</td>
                        <td className={`num ${mismatch ? "font-semibold text-red-700" : ""}`}>{formatINR(ln.declared_line_total_paise)}</td>
                        <td className="num font-semibold">{formatINR(ln.computed_line_total_paise)}</td>
                        <td className="num">
                          {ln.market_benchmark_paise != null ? (
                            ln.market_benchmark_url
                              ? <a href={ln.market_benchmark_url} target="_blank" rel="noopener noreferrer" className="font-semibold text-teal-800 hover:underline">{formatINR(ln.market_benchmark_paise)}<span className="sr-only"> (opens source in a new tab)</span></a>
                              : <span className="font-semibold">{formatINR(ln.market_benchmark_paise)}</span>
                          ) : <span className="text-slate-400">Not benchmarked</span>}
                        </td>
                        <td className="min-w-56 max-w-sm text-xs">
                          <AuditBadge classification={ln.audit_classification} />
                          <p className="mt-1 text-slate-700">{ln.audit_notes}</p>
                        </td>
                      </tr>;
                    })}
                  </tbody>
                </table>
              </div>

              {(project.quotation.payment_terms || project.quotation.delivery_terms || project.quotation.warranty_terms) && <dl className="grid gap-3 text-sm sm:grid-cols-3">
                {([["Payment terms", project.quotation.payment_terms], ["Delivery terms", project.quotation.delivery_terms], ["Warranty terms", project.quotation.warranty_terms]] as const).map(([label, value]) => <div key={label} className="sp-card p-3"><dt className="sp-kpi-label">{label}</dt><dd className="mt-1 text-slate-800">{value || "Not stated"}</dd></div>)}
              </dl>}

              <button
                type="button"
                onClick={() => {
                  handleDraftAction("negotiation_email");
                  setTab("actions");
                }}
                className="sp-button sp-button--dark"
              >
                <FileText className="h-4 w-4" aria-hidden="true" />
                Draft evidence-backed negotiation email
              </button>
            </>
          )}
        </div>
      )}

      {/* TAB 6: Procurement Stress Test & Rescue Simulator */}
      {tab === "rescue" && (
        <div className="grid gap-5 lg:grid-cols-12">
          <div className="sp-card space-y-5 p-5 lg:col-span-5">
            <h2 className="flex items-center gap-2 text-base font-bold text-slate-900">
              <Flame className="h-4 w-4 text-amber-600" aria-hidden="true" />
              Simulate a supply disruption
            </h2>
            <p className="text-xs text-slate-600">
              Simulated failures never overwrite original evidence snapshots.
            </p>

            <div>
              <p className="text-xs font-semibold text-slate-800">
                Simulate Supplier Out of Stock / Unavailable:
              </p>
              <div className="mt-2 space-y-1.5">
                {uniqueSuppliers.map((sup) => (
                  <label
                    key={sup.domain}
                    htmlFor={`disable-${sup.domain}`}
                    className="flex min-h-11 cursor-pointer items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-sm transition-colors hover:border-amber-300 has-[:checked]:border-amber-400 has-[:checked]:bg-amber-50"
                  >
                    <input
                      type="checkbox"
                      id={`disable-${sup.domain}`}
                      checked={disabledSuppliers.includes(sup.domain)}
                      onChange={(e) => {
                        setDisabledSuppliers((prev) =>
                          e.target.checked
                            ? [...prev, sup.domain]
                            : prev.filter((d) => d !== sup.domain)
                        );
                      }}
                      className="h-4 w-4 accent-amber-600"
                    />
                    <span>{sup.name}</span>
                  </label>
                ))}
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="rescue-budget" className="block text-sm font-semibold text-slate-800">
                  Revised Budget (INR)
                </label>
                <input
                  id="rescue-budget"
                  type="number"
                  value={rescueBudgetINR}
                  onChange={(e) => setRescueBudgetINR(e.target.value)}
                  placeholder="Optional"
                  className="sp-input"
                />
              </div>
              <div>
                <label htmlFor="rescue-maxsup" className="block text-sm font-semibold text-slate-800">
                  Revised Max Suppliers
                </label>
                <input
                  id="rescue-maxsup"
                  type="number"
                  min={1}
                  value={rescueMaxSup}
                  onChange={(e) => setRescueMaxSup(e.target.value)}
                  placeholder="Optional"
                  className="sp-input"
                />
              </div>
            </div>

            <button
              type="button"
                onClick={handleRunRescue}
              disabled={!canEdit || !!busyMsg || requirementsDirty}
              className="sp-button w-full border-amber-700 bg-amber-700 text-white hover:bg-amber-800 hover:text-white"
            >
              <Sliders className="h-4 w-4" aria-hidden="true" />
              Run adaptive CP-SAT rescue
            </button>
          </div>

          <div className="sp-card space-y-4 p-5 lg:col-span-7">
            <h3 className="text-base font-bold text-slate-900">
              Revised plan &amp; explainable change report
            </h3>
            {rescueResult && rescueInputs !== currentRescueInputs && <p role="status" className="mb-3 rounded-lg bg-amber-50 p-3 text-sm font-semibold text-amber-900">Scenario inputs changed. These results belong to the previous inputs; run again to update.</p>}
            {!rescueResult ? (
              <p className="text-sm text-slate-500">
                Select one or more disruption scenarios, then run the adaptive CP-SAT rescue.
              </p>
            ) : (
              <div className="space-y-4">
                <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950">
                  <p className="font-semibold">{rescueResult.change_summary}</p>
                  {rescueResult.cost_delta_paise !== null && (
                    <p className="mt-1 text-xs">
                      Cost Delta:{" "}
                      <strong>
                        {rescueResult.cost_delta_paise > 0 ? "+" : ""}
                        {formatINR(rescueResult.cost_delta_paise)}
                      </strong>
                    </p>
                  )}
                </div>

                {rescueResult.switched_items.length > 0 && (
                  <div className="space-y-2">
                    <p className="text-xs font-bold uppercase tracking-wider text-slate-500">
                      Item-Level Rerouting ({rescueResult.switched_items.length})
                    </p>
                    {rescueResult.switched_items.map((sw, i) => (
                      <div
                        key={i}
                        className="rounded-xl border border-slate-200 p-3 text-xs"
                      >
                        <div className="flex items-center justify-between font-semibold text-slate-900">
                          <span>{sw.item_name}</span>
                          <span>
                            {sw.previous_supplier} &rarr;{" "}
                            <span className="text-teal-700">{sw.new_supplier}</span>
                          </span>
                        </div>
                        <p className="mt-1 text-slate-600">{sw.reason}</p>
                      </div>
                    ))}
                  </div>
                )}

                {rescueResult.revised_optimisation.infeasibility_diagnosis && (
                  <div className="rounded-xl border border-red-200 bg-red-50 p-3.5 text-xs text-red-900">
                    <p className="font-bold">Unresolved Constraint Diagnosis:</p>
                    <ul className="mt-1 list-disc pl-4">
                      {rescueResult.revised_optimisation.infeasibility_diagnosis.reasons.map(
                        (r, idx) => (
                          <li key={idx}>{r}</li>
                        )
                      )}
                    </ul>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 7: Evidence Graph & Action Centre */}
      {tab === "actions" && (
        <div className="space-y-5">
          <DecisionChecklist project={project} plan={activePlan} unsaved={requirementsDirty || draftsDirty} onInspect={(offer, field) => setEvidenceModal({ offer, match: project.matches_by_offer[offer.id] ?? null, field })} />
          <div className="sp-card flex flex-wrap items-center justify-between gap-3 p-5">
            <div>
              <h2 className="text-base font-bold text-slate-900">
                Action centre &amp; exports
              </h2>
              <p className="text-xs text-slate-600">
                Human approval required. SourcePilot never sends emails or places orders without explicit sign-off.
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => handleDraftAction("rfq")}
                className="sp-button sp-button--primary"
              >
                Generate RFQ draft
              </button>
              <button
                type="button"
                onClick={() => handleDraftAction("negotiation_email")}
                className="sp-button sp-button--dark"
              >
                Generate negotiation draft
              </button>
              <a
                onClick={checkExport} href={`${API_BASE}/api/v1/projects/${projectId}/export?format=md&plan_id=${activePlan?.id ?? ""}`}
                className="sp-button"
              >
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                Approval Summary (.md)
              </a>
            </div>
          </div>

          {project.action_drafts.map(d => {
            const supMatch = d.supplier_domain ? allOffers.find(o => o.supplier_domain === d.supplier_domain) : undefined;
            const supTrust = d.supplier_domain ? trustByDomain[d.supplier_domain] : undefined;
            return <ActionDraftEditor key={d.id} projectId={projectId} draft={d} buffer={draftBuffers[d.id]} disabled={!canDraft || !!busyMsg || requirementsDirty} canApprove={canApprove}
              initialEmail={supMatch?.supplier_email ?? ""}
              initialPhone={supTrust?.place?.phone ?? supMatch?.supplier_phone ?? ""}
              onChange={buffer => setDraftBuffers(previous => ({ ...previous, [d.id]: buffer }))}
              onBusyChange={busy => { operationLock.current = busy; setBusyMsg(busy ? "Saving action draft…" : null); }}
              onSaved={saved => {
                setProject(previous => previous ? { ...previous, action_drafts: previous.action_drafts.map(existing => existing.id === saved.id ? saved : existing) } : previous);
                setDraftBuffers(previous => { const next = { ...previous }; delete next[saved.id]; return next; });
              }} />;
          })}
          {Object.entries(draftBuffers).filter(([id]) => !project.action_drafts.some(draft => draft.id === id)).map(([id, buffer]) => <article className="rounded-xl border border-amber-300 bg-amber-50 p-4" key={id}><h3 className="font-semibold">Recovered text from an earlier draft</h3><p className="mt-1 text-sm">This draft is no longer attached to the current plan. Copy its text for review or discard the local copy.</p><label className="mt-3 block text-sm font-semibold" htmlFor={"recovered-" + id}>{buffer.subject}</label><textarea id={"recovered-" + id} className="sp-input" readOnly value={buffer.body} /><button type="button" className="sp-button mt-3" onClick={() => setDraftBuffers(previous => { const next = { ...previous }; delete next[id]; return next; })}>Discard recovered copy</button></article>)}
          <details className="sp-card p-4"><summary className="flex min-h-11 cursor-pointer items-center text-sm font-semibold">Explore the evidence graph and field sources</summary><div className="mt-4"><EvidenceGraph project={project} plan={activePlan} onSelect={(offer, match, field) => setEvidenceModal({ offer, match, field })} /></div></details>
          <ResearchUtilities projectId={projectId} offers={allOffers} />
          <button type="button" className="sp-button no-print" disabled={requirementsDirty || draftsDirty || !!busyMsg} onClick={() => window.print()}>Print Approval Report</button>
          <ProofPackButton lineCount={activePlan?.line_items.length ?? 0} onCapture={handleCaptureProofPack} busy={proofBusy} disabled={!canEdit || !activePlan || !!busyMsg || requirementsDirty || draftsDirty} />
          <ApprovalView project={project} plan={activePlan} unsaved={requirementsDirty || draftsDirty} proofs={proofs} />
          <PurchasingHandoff projectId={projectId} plan={activePlan} drafts={project.action_drafts} readOnly={!canEdit} />
          <ProjectTeam projectId={projectId} />
        </div>
      )}

          <div className="print-only"><ApprovalView project={project} plan={activePlan} unsaved={requirementsDirty || draftsDirty} proofs={proofs} /></div>
        </div>
      </div>
      <EvidenceDialog
        offer={evidenceModal?.offer || null}
        match={evidenceModal?.match || null}
        field={evidenceModal?.field}
        proofs={evidenceModal?.offer ? proofs.filter(p => p.offerId === evidenceModal.offer.id) : undefined}
        onClose={() => setEvidenceModal(null)}
      />
    </div>
  );
}

function ProjectWorkspaceLoader() {
  const { id } = useParams<{ id: string }>();
  return <ProjectWorkspaceInner key={id} />;
}

export default function ProjectWorkspacePage() {
  return (
    <Suspense
      fallback={
        <div className="mx-auto max-w-7xl px-4 py-10 sm:px-6" aria-busy="true">
          <div className="h-10 w-72 animate-pulse rounded-lg bg-slate-200" />
          <div className="mt-6 h-80 animate-pulse rounded-2xl bg-slate-200" />
        </div>
      }
    >
      <ProjectWorkspaceLoader />
    </Suspense>
  );
}
