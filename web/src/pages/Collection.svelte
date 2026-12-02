<script lang="ts">
  import DataTable from "../components/DataTable.svelte";
  import DateRange from "../components/DateRange.svelte";
  import ExportMenu from "../components/ExportMenu.svelte";
  import Icon from "../components/Icon.svelte";
  import PageHeader from "../components/PageHeader.svelte";
  import StatCard from "../components/StatCard.svelte";
  import { get } from "../lib/api";
  import { thisMonth } from "../lib/dates";
  import { dateTime, longDate, rupees } from "../lib/format";
  import { router, setQuery } from "../lib/router.svelte";

  type Entry = { id: string; invoice_id: string; invoice_no: string; bill_date: string; patient_name: string;
    amount: string; mode: string; reference: string | null; received_at: string; received_on: string; received_by_name: string };
  type Collection = { total: number; amount: string; page: number; size: number; items: Entry[] };
  let data = $state<Collection | null>(null);
  let error = $state("");
  let loading = $state(true);
  let reload = $state(0);

  const q = $derived(router.query);
  const month = thisMonth();
  const allTime = $derived(q.get("from") === "all");
  const from = $derived(allTime ? "" : q.get("from") ?? month.from);
  const to = $derived(allTime ? "" : q.get("to") ?? (q.has("from") ? "" : month.to));
  const page = $derived(Number(q.get("page") ?? 1) || 1);
  const size = 25;
  const query = $derived({ from: allTime ? undefined : from, to: allTime ? undefined : to, page, size });
  const exportQuery = $derived({ from: allTime ? undefined : from, to: allTime ? undefined : to, all: allTime || undefined });

  const setRange = (f: string, t: string) => setQuery(!f && !t ? { from: "all", to: null, page: null }
    : f === month.from && t === month.to ? { from: null, to: null, page: null } : { from: f, to: t, page: null });

  $effect(() => {
    const ctrl = new AbortController();
    void reload;
    loading = true;
    get<Collection>("/api/collection", query, ctrl.signal)
      .then((result) => { data = result; error = ""; })
      .catch((e) => { if (e.name !== "AbortError") error = e.message; })
      .finally(() => { if (!ctrl.signal.aborted) loading = false; });
    return () => ctrl.abort();
  });
</script>

<PageHeader eyebrow="Front desk" title="Collection" description="Dues received against bills from earlier dates.">
  {#snippet actions()}
    <button class="btn btn-outline no-print" type="button" disabled={!data || data.total === 0 || loading} onclick={() => window.print()}><Icon name="printer" /> Print</button>
    <span class="no-print"><ExportMenu path="/api/collection/export" kind="report" query={exportQuery} label="Export" disabled={!data || data.total === 0 || loading} /></span>
  {/snippet}
</PageHeader>

<div class="collection-toolbar no-print">
  <DateRange id="collection" {from} {to} anyLabel="All time" compact onchange={setRange} />
</div>

<div class="collection-stats">
  <StatCard label="Dues collected" value={rupees(data?.amount ?? 0)} note={`${data?.total ?? 0} payments · ${from && to ? `${longDate(from)} – ${longDate(to)}` : "All dates"}`} icon="wallet" />
</div>

<section class="card">
  <DataTable label="Collected dues" rows={data?.items ?? []} {loading} {error} onretry={() => reload++}
    page={data ? { page: data.page, size: data.size, total: data.total } : null}
    rowHref={(entry) => `/bills/${entry.invoice_id}`} empty={{ icon: "wallet", title: "No dues collected in this date range." }}
    columns={[
      { key: "bill", label: "Bill", value: (entry) => entry.invoice_no, class: "cell-title", mobile: "title" },
      { key: "patient", label: "Patient", value: (entry) => entry.patient_name },
      { key: "bill-date", label: "Bill date", value: (entry) => longDate(entry.bill_date), nowrap: true },
      { key: "received-date", label: "Received date", value: (entry) => longDate(entry.received_on), nowrap: true },
      { key: "amount", label: "Collected", value: (entry) => rupees(entry.amount), align: "right", class: "cell-title", mobile: "end" },
      { key: "mode", label: "Method", value: (entry) => entry.mode.toUpperCase() },
      { key: "received", label: "Received", value: (entry) => dateTime(entry.received_at), nowrap: true },
      { key: "by", label: "Received by", value: (entry) => entry.received_by_name },
    ]} />
</section>

<style>
  .collection-toolbar { margin-bottom: 16px; }
  .collection-stats { display: flex; flex-wrap: wrap; gap: 16px; margin-bottom: 16px; }
  .collection-stats :global(.stat-card) { display: inline-flex; flex: 0 1 320px; }
  @media print {
    .collection-toolbar { display: none; }
    :global(.no-print) { display: none !important; }
  }
  @media (max-width: 640px) {
    .collection-stats :global(.stat-card) { flex-basis: 100%; }
  }
</style>
