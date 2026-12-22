import { Button, Card, Space, Tabs, Typography } from "antd";
import { ReloadOutlined } from "@ant-design/icons";
import {
  CourierApplicationsTable,
  PartnerApplicationsTable,
} from "../components/ApplicationsTables";
import { usePendingCouriers, usePendingPartners } from "../hooks/useModeration";

export function ApplicationsPage() {
  const couriers = usePendingCouriers();
  const partners = usePendingPartners();

  const reloadAll = () => {
    couriers.reload();
    partners.reload();
  };

  return (
    <div>
      <div className="page-title-row">
        <div>
          <Typography.Title level={3}>Заявки</Typography.Title>
          <Typography.Text type="secondary">
            Очередь модерации курьеров и партнёров из живого API
          </Typography.Text>
        </div>
        <Button icon={<ReloadOutlined />} onClick={reloadAll}>
          Обновить
        </Button>
      </div>

      <Card>
        <Tabs
          items={[
            {
              key: "couriers",
              label: `Курьеры (${couriers.items.length})`,
              children: (
                <CourierApplicationsTable
                  items={couriers.items}
                  loading={couriers.loading}
                  error={couriers.error}
                  onReload={couriers.reload}
                />
              ),
            },
            {
              key: "partners",
              label: `Партнёры (${partners.items.length})`,
              children: (
                <Space direction="vertical" style={{ width: "100%" }} size="middle">
                  <PartnerApplicationsTable
                    items={partners.items}
                    loading={partners.loading}
                    error={partners.error}
                    onReload={partners.reload}
                  />
                </Space>
              ),
            },
          ]}
        />
      </Card>
    </div>
  );
}
