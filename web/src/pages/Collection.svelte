<script lang="ts">
  import { onMount } from "svelte";
  import DataTable from "../components/DataTable.svelte";
  import PageHeader from "../components/PageHeader.svelte";
  import StatCard from "../components/StatCard.svelte";
  import { get } from "../lib/api";
  import { dateTime, longDate, rupees } from "../lib/format";

  type Entry = { id: string; invoice_id: string; invoice_no: string; bill_date: string; patient_name: string;
    amount: string; mode: string; reference: string; received_at: string; received_by_name: string };
  type Collection = { day: string; total: string; count: number; items: Entry[] };
  let data = $state<Collection | null>(null);
  let error = $state("");
  let loading = $state(true);
  let reload = $state(0);
  $effect(() => {
    const ctrl = new AbortController();
    void reload;
    loading = true;
    get<Collection>("/api/collection/today", {}, ctrl.signal)
      .then((result) => { data = result; error = ""; })
      .catch((e) => { if (e.name !== "AbortError") error = e.message; })
      .finally(() => { if (!ctrl.signal.aborted) loading = false; });
    return () => ctrl.abort();
  });
</script>

<PageHeader eyebrow="Front desk" title="Collection" description="Dues received today for bills from earlier dates." />

<div class="stats-grid">
  <StatCard label="Collected today" value={rupees(data?.total ?? 0)} note={data?.day ? longDate(data.day) : "Today"} icon="wallet" />
  <StatCard label="Payments" value={String(data?.count ?? 0)} note="Against earlier bills" icon="receipt" />
</div>

<section class="card">
  <DataTable label="Today's collection" rows={data?.items ?? []} {loading} {error} onretry={() => reload++}
    rowHref={(entry) => `/bills/${entry.invoice_id}`} empty={{ icon: "wallet", title: "No dues collected today." }}
    columns={[
      { key: "bill", label: "Bill", value: (entry) => entry.invoice_no, class: "cell-title", mobile: "title" },
      { key: "patient", label: "Patient", value: (entry) => entry.patient_name },
      { key: "date", label: "Bill date", value: (entry) => longDate(entry.bill_date), nowrap: true },
      { key: "amount", label: "Collected", value: (entry) => rupees(entry.amount), align: "right", class: "cell-title", mobile: "end" },
      { key: "mode", label: "Method", value: (entry) => entry.mode.toUpperCase() },
      { key: "received", label: "Received", value: (entry) => dateTime(entry.received_at), nowrap: true },
      { key: "by", label: "Received by", value: (entry) => entry.received_by_name },
    ]} />
</section>
