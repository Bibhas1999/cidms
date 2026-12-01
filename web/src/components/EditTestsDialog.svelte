<script lang="ts">
  import { tooltip } from "../lib/tooltip";
  import { ApiError, get, put } from "../lib/api";
  import type { Bill, BillLine, LabTest } from "../lib/bill-types";
  import { rupees } from "../lib/format";
  import { session } from "../lib/session.svelte";
  import { notify, notifyError } from "../lib/toast.svelte";
  import TestPicker from "./TestPicker.svelte";
  import Dialog from "./Dialog.svelte";
  import Field from "./Field.svelte";
  import Icon from "./Icon.svelte";

  // Add more tests to a saved bill, or take off tests not started yet. The server prices new tests from the
  // catalogue, keeps the old tests at the price they were billed at, and records the reason.
  let { open = $bindable(false), bill, onsaved }: { open?: boolean; bill: Bill; onsaved: (b: Bill) => void } = $props();

  interface Row { line?: BillLine; test?: LabTest; quantity: number; unitPrice: number }
  let rows = $state<Row[]>([]);
  let reason = $state("");
  let errors = $state<Record<string, string>>({});
  let saving = $state(false);
  let discountKind = $state<"percent" | "amount">("percent");
  let discountValue = $state("");
  let maxDiscount = $state<number | null>(null);

  $effect(() => {
    get<{ max_discount_percent?: string }>("/api/settings")
      .then((settings) => { maxDiscount = settings.max_discount_percent === undefined ? null : Number(settings.max_discount_percent); })
      .catch(() => {});
  });
  const overLimitOk = $derived(session.can("billing.discount_over_limit"));

  $effect(() => {
    if (open) {
      rows = bill.items.filter((l) => l.status !== "cancelled").map((l) => ({ line: l, quantity: l.quantity, unitPrice: Number(l.unit_price) }));
      discountKind = bill.discount_type === "amount" ? "amount" : "percent";
      discountValue = bill.discount_type === "none" ? "" : String(Number(bill.discount_value));
      reason = ""; errors = {};
    }
  });

  const testId = (r: Row) => r.line?.test_id ?? r.test?.id ?? "";
  const selected = $derived(new Set(rows.map(testId)));
  // Tests already scanned, reported or delivered stay on the bill.
  const locked = $derived(new Set(rows.filter((r) => r.line && r.line.status !== "billed").map(testId)));

  function toggle(t: LabTest, on: boolean) {
    if (on && !selected.has(t.id)) {
      // Ticking a test that was on the bill before brings that line back (at the price it was billed at).
      const before = bill.items.find((l) => l.test_id === t.id && l.status !== "cancelled");
      rows.push(before ? { line: before, quantity: before.quantity, unitPrice: Number(before.unit_price) } : { test: t, quantity: 1, unitPrice: Number(t.price) });
    }
    if (!on) rows = rows.filter((r) => testId(r) !== t.id || locked.has(t.id));
  }

  function addMany(tests: LabTest[]) {
    for (const t of tests) toggle(t, true);
  }

  const price = (r: Row) => Number(r.unitPrice);
  // A quantity outside 1–20 (or not whole) shows an error under the table at once; saving waits until it's right.
  const qtyOk = (q: unknown) => Number.isInteger(q) && (q as number) >= 1 && (q as number) <= 20;
  const qtyProblems = $derived(rows.filter((r) => !qtyOk(r.quantity))
    .map((r) => `${r.line?.test_name ?? r.test?.name}: the quantity must be a whole number from 1 to 20.`));
  const priceOk = (value: unknown) => Number.isFinite(Number(value)) && Number(value) >= 0 && Number(value) <= 10_000_000 && Number.isInteger(Number((Number(value) * 100).toFixed(7)));
  const priceProblems = $derived(rows.filter((r) => !priceOk(r.unitPrice))
    .map((r) => `${r.line?.test_name ?? r.test?.name}: enter a price from ₹0 to ₹1,00,00,000 with up to 2 decimal places.`));
  const subtotal = $derived(rows.reduce((s, r) => s + price(r) * (qtyOk(r.quantity) ? r.quantity : 0), 0));
  const discountType = $derived(Number(discountValue) > 0 ? discountKind : "none");
  const discountAmount = $derived(discountType === "percent" ? Math.round(subtotal * Number(discountValue)) / 100
    : discountType === "amount" ? Math.min(subtotal, Math.round(Number(discountValue) * 100) / 100) : 0);
  const discountProblem = $derived.by(() => {
    if (!discountValue) return "";
    const value = Number(discountValue);
    if (!Number.isFinite(value) || value < 0) return "Enter a discount of 0 or more.";
    if (discountKind === "percent" && value > 100) return "A discount can't be more than 100%.";
    if (discountKind === "amount" && value > subtotal) return `A discount can't be more than the subtotal, ${rupees(subtotal)}.`;
    return "";
  });
  const overLimit = $derived(maxDiscount !== null && subtotal > 0 && discountAmount * 100 > subtotal * maxDiscount);
  const added = $derived(rows.filter((r) => r.test).length);
  const removed = $derived(bill.items.filter((l) => l.status !== "cancelled" && !rows.some((r) => r.line?.id === l.id)).length);
  const testsUnchanged = $derived(!added && !removed && rows.every((r) => !!r.line && r.quantity === r.line.quantity && r.unitPrice === Number(r.line.unit_price)));
  const discountUnchanged = $derived(discountType === bill.discount_type && Number(discountValue) === Number(bill.discount_value));
  const unchanged = $derived(testsUnchanged && discountUnchanged);

  async function save() {
    errors = {};
    saving = true;
    try {
      const updated = await put<Bill>(`/api/bills/${bill.id}`, {
        referring_doctor_id: bill.referring_doctor_id, referring_doctor_name: bill.referring_doctor_id ? "" : bill.referring_doctor_name,
        referring_doctor_qualification: bill.referring_doctor_qualification, referring_doctor_phone: bill.referring_doctor_phone,
        lines: rows.map((r) => (r.line ? { id: r.line.id, quantity: r.quantity, unit_price: r.unitPrice } : { test_id: r.test!.id, quantity: r.quantity, unit_price: r.unitPrice })),
        discount_type: discountType, discount_value: discountType === "none" ? "0" : discountValue, notes: bill.notes, reason,
      });
      open = false;
      notify(`New total ${rupees(updated.total)}${Number(updated.due) > 0 ? `, ${rupees(updated.due)} due` : ""}.`, { title: "Tests changed" });
      onsaved(updated);
    } catch (e) {
      if (e instanceof ApiError && Object.keys(e.fieldErrors).length) errors = e.fieldErrors;
      else notifyError(e, { title: "Couldn't change the tests" });
    } finally {
      saving = false;
    }
  }
</script>

<Dialog bind:open title="Change tests on {bill.invoice_no}" icon="flask" tone="info" wide
        description="Add or remove tests that haven't been started, change their prices or quantities, and give a reason for each change.">
  <div class="stack">
    <TestPicker {selected} {locked} ontoggle={toggle} onaddmany={addMany} />
    {#if errors.lines}<p class="field-error"><Icon name="alert" size="sm" />{errors.lines}</p>{/if}
    <div class="table-wrap"><table class="table" style="min-width: 0">
      <thead><tr><th>Test</th><th class="num">Price</th><th class="num" style="width: 100px">Qty</th><th class="num">Amount</th><th><span class="sr-only">Remove</span></th></tr></thead>
      <tbody>
        {#each rows as r, i (r.line?.id ?? r.test?.id)}
          {@const started = !!r.line && r.line.status !== "billed"}
          <tr>
            <td><div class="cell-title">{r.line?.test_name ?? r.test?.name}
              {#if r.test}<span class="badge badge-success badge-plain" style="height: 20px">New</span>{/if}</div>
              <div class="cell-sub">{r.line?.department_name ?? r.test?.department.name}{#if started} · already {r.line?.status}{/if}</div></td>
            <td class="num"><label class="sr-only" for="edit-price-{i}">Price for {r.line?.test_name ?? r.test?.name}</label>
              <input id="edit-price-{i}" class="input input-sm money" style="width: 110px; text-align: right" type="number" min="0" max="10000000" step="0.01" inputmode="decimal"
                     bind:value={r.unitPrice} aria-invalid={!priceOk(r.unitPrice)} disabled={started} /></td>
            <td class="num"><input class="input input-sm tabular" style="width: 70px; text-align: right" type="number" min="1" max="20"
                                   aria-label="Quantity" bind:value={r.quantity} aria-invalid={!qtyOk(r.quantity)} disabled={started} /></td>
            <td class="num money">{rupees(price(r) * r.quantity)}</td>
            <td class="num">
              {#if !started}<button class="btn btn-ghost-destructive btn-icon btn-sm" aria-label="Take off {r.line?.test_name ?? r.test?.name}" use:tooltip={"Take this test off the bill"} onclick={() => rows.splice(i, 1)}><Icon name="x" size="sm" /></button>{/if}
            </td>
          </tr>
        {/each}
      </tbody>
    </table></div>
    {#each qtyProblems as message (message)}<p class="field-error" role="alert"><Icon name="alert" size="sm" />{message}</p>{/each}
    {#each priceProblems as message (message)}<p class="field-error" role="alert"><Icon name="alert" size="sm" />{message}</p>{/each}
    <div class="row-between text-sm">
      <span class="text-muted">{added} added · {removed} taken off</span>
      <span>Subtotal <strong class="money">{rupees(subtotal)}</strong></span>
    </div>
    <Field id="edit-discount-value" label="Discount" error={discountProblem || errors.discount_value}>
      {#snippet children({ invalid, describedby })}
        <div class="row">
          <div class="disc-kind" role="radiogroup" aria-label="Discount in">
            <label class:is-on={discountKind === "percent"}><input type="radio" name="edit-disc-kind" value="percent" bind:group={discountKind} /> %<span class="sr-only"> Percent</span></label>
            <label class:is-on={discountKind === "amount"}><input type="radio" name="edit-disc-kind" value="amount" bind:group={discountKind} /> ₹<span class="sr-only"> Rupees</span></label>
          </div>
          <input id="edit-discount-value" class="input money" style="max-width: 150px" type="number" min="0"
                 max={discountKind === "percent" ? 100 : subtotal} step={discountKind === "percent" ? "1" : "0.01"}
                 inputmode="decimal" placeholder={discountKind === "percent" ? "0 %" : "₹ 0"}
                 aria-label={discountKind === "percent" ? "Discount percent" : "Discount in rupees"}
                 bind:value={discountValue} aria-invalid={invalid} aria-describedby={describedby} />
        </div>
      {/snippet}
    </Field>
    {#if overLimit && !overLimitOk}<p class="field-error" role="alert"><Icon name="alert" size="sm" />Above the centre's {maxDiscount}% limit: an owner must approve it.</p>{/if}
    <div class="row-between text-sm">
      <span class="text-muted">Discount {discountAmount ? `− ${rupees(discountAmount)}` : "—"}</span>
      <span>Total <strong class="money">{rupees(subtotal - discountAmount)}</strong></span>
    </div>
    <Field id="edit-reason" label="Reason for the change" required error={errors.reason} hint="Kept in the bill's history, e.g. Doctor changed the test price.">
      {#snippet children({ invalid, describedby })}<input id="edit-reason" class="input" bind:value={reason} aria-invalid={invalid} aria-describedby={describedby} />{/snippet}
    </Field>
  </div>
  {#snippet footer()}
    <button class="btn btn-outline" type="button" onclick={() => (open = false)}>Cancel</button>
    <button class="btn btn-primary" type="button" disabled={saving || !rows.length || qtyProblems.length > 0 || priceProblems.length > 0 || !!discountProblem || (overLimit && !overLimitOk) || reason.trim().length < 3 || unchanged}
            onclick={save}><Icon name="check" /> {saving ? "Saving…" : "Save changes"}</button>
  {/snippet}
</Dialog>
