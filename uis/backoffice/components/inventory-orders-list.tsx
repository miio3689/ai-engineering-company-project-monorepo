"use client";

import Link from "next/link";

import { useLanguage } from "@/components/language-provider";
import { useInventoryOrders } from "@/hooks/use-inventory-orders";
import { formatOrderDate, formatQuantity } from "@/lib/inventory-format";
import type { Dictionary } from "@/lib/i18n";
import { EXIT_REASON_LABELS, type InventoryOrder } from "@/types/inventory";

type OrderMessages = Dictionary["inventory"]["orders"];

function orderType(order: InventoryOrder, m: OrderMessages) {
  return order.type === "inbound"
    ? { label: m.inbound, symbol: "↓", className: "bg-green-100 text-green-950" }
    : { label: m.outbound, symbol: "↑", className: "bg-amber-100 text-amber-950" };
}

function orderDetail(order: InventoryOrder) {
  return order.type === "inbound"
    ? order.supplier_name
    : EXIT_REASON_LABELS[order.reason];
}

function orderSummary(orders: InventoryOrder[], m: OrderMessages) {
  const inbound = orders.filter((order) => order.type === "inbound").length;
  const outbound = orders.length - inbound;

  return m.summary(orders.length, inbound, outbound);
}

function InventoryOrderType({ order }: { order: InventoryOrder }) {
  const { t } = useLanguage();
  const type = orderType(order, t.inventory.orders);
  return (
    <span className={`inline-flex items-center gap-2 rounded px-2.5 py-1 font-semibold ${type.className}`}>
      <span aria-hidden="true">{type.symbol}</span>
      {type.label}
    </span>
  );
}

export default function InventoryOrdersList() {
  const { orders, unitsByIngredientId, loading, error, retry } = useInventoryOrders();
  const { t, localize, locale } = useLanguage();
  const m = t.inventory.orders;
  const dateLocale = locale("es-ES");

  if (loading) {
    return (
      <p role="status" className="rounded-lg border border-gray-200 bg-white p-5 text-gray-700">
        {m.loading}
      </p>
    );
  }

  if (error) {
    return (
      <div role="alert" className="grid gap-3 rounded-lg border border-red-300 bg-red-50 p-5 text-red-950">
        <p>{localize(error)}</p>
        <button
          type="button"
          onClick={retry}
          className="min-h-11 w-fit rounded border border-red-800 px-4 font-semibold underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2"
        >
          {t.inventory.retry}
        </button>
      </div>
    );
  }

  if (orders.length === 0) {
    return (
      <section className="grid gap-4 rounded-lg border border-gray-200 bg-white p-5">
        <p role="status" className="text-gray-700">{m.empty}</p>
        <div className="flex flex-wrap gap-4">
          <Link
            href="/inventory/orders/inbound"
            className="font-semibold text-orange-800 underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2"
          >
            {t.inventory.registerInbound}
          </Link>
          <Link
            href="/inventory/orders/outbound"
            className="font-semibold text-orange-800 underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2"
          >
            {t.inventory.registerOutbound}
          </Link>
        </div>
      </section>
    );
  }

  return (
    <section className="grid min-w-0 gap-4" aria-label={m.aria}>
      <p className="font-semibold text-gray-800">{orderSummary(orders, m)}</p>

      <div className="hidden min-w-0 overflow-x-auto rounded-lg border border-gray-200 bg-white md:block">
        <table className="w-full min-w-[980px] border-collapse text-left text-sm text-gray-800">
          <caption className="sr-only">{m.caption}</caption>
          <thead className="bg-gray-100 text-xs uppercase text-gray-700">
            <tr>
              <th scope="col" className="px-4 py-3">{m.date}</th>
              <th scope="col" className="px-4 py-3">{m.type}</th>
              <th scope="col" className="px-4 py-3">{m.ingredient}</th>
              <th scope="col" className="px-4 py-3">{m.quantity}</th>
              <th scope="col" className="px-4 py-3">{m.detail}</th>
              <th scope="col" className="px-4 py-3">{t.inventory.location}</th>
              <th scope="col" className="px-4 py-3">{m.user}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-200">
            {orders.map((order) => (
              <tr key={`${order.type}-${order.id}`} className="align-middle">
                <td className="whitespace-nowrap px-4 py-4">{localize(formatOrderDate(order.created_at, dateLocale))}</td>
                <td className="px-4 py-4"><InventoryOrderType order={order} /></td>
                <td className="px-4 py-4">
                  <span className="block font-semibold">{order.name}</span>
                  <span className="text-gray-600">{order.sku}</span>
                </td>
                <td className="whitespace-nowrap px-4 py-4">
                  {formatQuantity(order.quantity, dateLocale)}{unitsByIngredientId[order.ingredient_id]
                    ? ` ${unitsByIngredientId[order.ingredient_id]}`
                    : ""}
                </td>
                <td className="px-4 py-4">
                  <span className="text-gray-600">
                    {order.type === "inbound" ? m.supplierPrefix : m.reasonPrefix}
                  </span>
                  {localize(orderDetail(order))}
                </td>
                <td className="whitespace-nowrap px-4 py-4">{t.inventory.locationLabel(order.location_id)}</td>
                <td className="px-4 py-4">{order.user_uuid}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <ul className="grid gap-3 md:hidden" aria-label={m.mobileAria}>
        {orders.map((order) => (
          <li key={`${order.type}-${order.id}`} className="grid gap-3 rounded-lg border border-gray-200 bg-white p-4 text-sm text-gray-800">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <InventoryOrderType order={order} />
              <time className="text-gray-600">{localize(formatOrderDate(order.created_at, dateLocale))}</time>
            </div>
            <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-2">
              <dt className="font-semibold">{m.ingredient}</dt>
              <dd>{order.name} <span className="text-gray-600">({order.sku})</span></dd>
              <dt className="font-semibold">{m.quantity}</dt>
              <dd>
                {formatQuantity(order.quantity, dateLocale)}{unitsByIngredientId[order.ingredient_id]
                  ? ` ${unitsByIngredientId[order.ingredient_id]}`
                  : ""}
              </dd>
              <dt className="font-semibold">
                {order.type === "inbound" ? m.supplier : m.reason}
              </dt>
              <dd>{localize(orderDetail(order))}</dd>
              <dt className="font-semibold">{t.inventory.location}</dt>
              <dd>{t.inventory.locationLabel(order.location_id)}</dd>
              <dt className="font-semibold">{m.user}</dt>
              <dd className="break-all">{order.user_uuid}</dd>
            </dl>
          </li>
        ))}
      </ul>
    </section>
  );
}