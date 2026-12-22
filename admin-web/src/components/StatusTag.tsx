import { Tag } from "antd";
import { orderStatusActive, orderStatusLabel } from "../utils/labels";

export function StatusTag({ status }: { status: string }) {
  return (
    <Tag
      className={`mono-tag ${orderStatusActive(status) ? "mono-tag--solid" : ""}`}
    >
      {orderStatusLabel(status)}
    </Tag>
  );
}
