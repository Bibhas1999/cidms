<script lang="ts">
  import DataTable from "../components/DataTable.svelte";
  import DateRange from "../components/DateRange.svelte";
  import ExportMenu from "../components/ExportMenu.svelte";
  import FilterBar from "../components/FilterBar.svelte";
  import PageHeader from "../components/PageHeader.svelte";
  import StatCard from "../components/StatCard.svelte";
  import { get } from "../lib/api";
  import { PAYMENT_MODES } from "../lib/bill-types";
  import { rangeLabel, todayRange } from "../lib/dates";
  import { count, dateTime, longDate, rupees } from "../lib/format";
  import { router, setQuery } from "../lib/router.svelte";

  type Entry = { id: string; invoice_id: string; invoice_no: string; bill_date: string; patient_name: string;
    amount: string; mode: string; reference: string | null; received_at: string; received_on: string; received_by_name: string };
  type Collection = { total: number; amount: string; summary_total: number; summary_amount: string; page: number; size: number; items: Entry[] };
  let data = $state<Collection | null>(null);
  let error = $state("");
  let loading = $state(true);
  let reload = $state(0);

  const q = $derived(router.query);
  const today = todayRange();
  const allTime = $derived(q.get("from") === "all");
  const from = $derived(allTime ? "" : q.get("from") ?? today.from);
  const to = $derived(allTime ? "" : q.get("to") ?? (q.has("from") ? "" : today.to));
  const search = $derived(q.get("search") ?? "");
  const mode = $derived(q.get("mode") ?? "");
  const page = $derived(Number(q.get("page") ?? 1) || 1);
  const size = 25;
  const filters = $derived({
    from: allTime ? undefined : from, to: allTime ? undefined : to, search: search || undefined, mode: mode || undefined,
  });
  const query = $derived({ ...filters, page, size });
  const exportQuery = $derived({ ...filters, all: allTime || undefined });

  const setRange = (f: string, t: string) => setQuery(!f && !t ? { from: "all", to: null, page: null }
    : f === today.from && t === today.to ? { from: null, to: null, page: null } : { from: f, to: t, page: null });
  const setFilter = (values: Record<string, string | null>) => setQuery({ ...values, page: null });
  const filtered = $derived(!!search || !!mode);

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
    <DateRange id="collection" {from} {to} anyLabel="All time" compact onchange={setRange} />
  {/snippet}
</PageHeader>

<div class="stat-row" aria-live="polite">
  <StatCard label="Dues collected" value={rupees(data?.summary_amount ?? 0)} note={rangeLabel(from, to)} icon="wallet" loading={!data} />
  <StatCard label="Payments" value={count(data?.summary_total ?? 0)} note="Against bills from earlier dates" icon="receipt" loading={!data} />
</div>

<section class="card" aria-label="Collected dues">
  <FilterBar placeholder="Patient name, mobile or bill number…" searchLabel="Search collected dues" moreKeys={["mode"]}
             labels={{ mode: "Payment method" }} noun="collected payments">
    {#snippet more()}
      <div class="field">
        <label class="label" for="collection-mode">Payment method</label>
        <select id="collection-mode" class="select" value={mode} onchange={(e) => setFilter({ mode: e.currentTarget.value })}>
          <option value="">Any method</option>
          {#each PAYMENT_MODES as [value, label] (value)}<option value={value}>{label}</option>{/each}
        </select>
      </div>
    {/snippet}
    {#snippet actions()}
      <ExportMenu path="/api/collection/export" kind="report" query={exportQuery} label="Export" disabled={!data || data.total === 0 || loading} />
    {/snippet}
  </FilterBar>
  <DataTable label="Collected dues" rows={data?.items ?? []} {loading} {error} onretry={() => reload++}
    page={data ? { page: data.page, size: data.size, total: data.total } : null}
    rowHref={(entry) => `/bills/${entry.invoice_id}`}
    empty={{ icon: "wallet", title: filtered ? "No collected dues match these filters." : "No dues collected in this date range." }}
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
