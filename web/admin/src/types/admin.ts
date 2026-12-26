export type PollStatus =
  | "running"
  | "billing_limited"
  | "cooldown_err14"
  | "hibernated"
  | "token_revoked"
  | "unbound";

export interface RegisteredCommand {
  command: string;
  description: string;
  max_freeze: number;
}

export interface OverviewData {
  total_tenants: number;
  active_pollers: number;
  status_counts: Record<string, number>;
  total_balance: number;
  total_frozen: number;
  unused_cdks: number;
  used_cdks: number;
  dynamic_route_count: number;
  message_count?: number;
  registered_commands: RegisteredCommand[];
  allowed_internal_hosts: string[];
}

export interface TenantRow {
  user_id: number;
  status: "active" | "banned";
  plan_type: "payg" | "subscription";
  balance: number;
  frozen_balance: number;
  expire_at: string | null;
  rate_limit_rpm: number;
  ilink_user_id: string | null;
  poll_status: PollStatus;
  poller_active: boolean;
  err14_streak: number;
  last_inbound_at: string | null;
}

export interface LedgerItem {
  id: number;
  user_id?: number;
  ilink_user_id?: string | null;
  change_type: string;
  amount: number;
  balance_after: number;
  handler_name: string | null;
  meta: Record<string, unknown> | null;
  created_at: string;
}

export interface TenantLedgerSummary {
  user_id: number;
  status: "active" | "banned";
  plan_type: "payg" | "subscription";
  balance: number;
  frozen_balance: number;
  expire_at: string | null;
  rate_limit_rpm: number;
  binding: {
    ilink_user_id: string;
    poll_status: PollStatus;
    last_inbound_at: string | null;
  } | null;
  ledger: LedgerItem[];
}

export interface CdkItem {
  code: string;
  reward_type: "credits" | "days";
  reward_value: number;
  status: "unused" | "used" | "revoked";
  batch_id: string;
  used_by: number | null;
  used_at: string | null;
  expires_at: string | null;
}

export type RouteType = "webhook" | "openai";

export interface RouteConfigJson {
  endpoint?: string;
  secret?: string;
  timeout_seconds?: number;
  max_freeze_credits?: number;
  fixed_cost?: number;
  base_url?: string;
  api_key?: string;
  model?: string;
  max_tokens?: number;
  credits_per_1k_tokens?: number;
  system_prompt?: string;
  description?: string;
}

export interface DynamicRouteItem {
  id: number;
  command: string;
  route_type: RouteType;
  config_json: RouteConfigJson;
  enabled: boolean;
}

export type MessageLogStatus =
  | "delivered"
  | "system"
  | "blocked"
  | "timeout"
  | "error"
  | "delivery_failed";

export interface MessageLogSummary {
  id: number;
  message_id: string;
  user_id: number;
  ilink_user_id: string;
  command: string | null;
  handler_name: string | null;
  status: MessageLogStatus;
  inbound_preview: string;
  reply_preview: string;
  api_endpoint: string | null;
  api_status_code: number | null;
  has_api_payload: boolean;
  charged_credits: number;
  elapsed_ms: number;
  error_message: string | null;
  created_at: string;
}

export interface MessageLogDetail {
  id: number;
  message_id: string;
  user_id: number;
  ilink_user_id: string;
  command: string | null;
  handler_name: string | null;
  status: MessageLogStatus;
  inbound_text: string;
  inbound_meta: Record<string, unknown> | null;
  api_endpoint: string | null;
  api_status_code: number | null;
  api_request: unknown;
  api_response: unknown;
  delivery_response: Array<Record<string, unknown>> | null;
  reply_text: string;
  error_message: string | null;
  charged_credits: number;
  elapsed_ms: number;
  created_at: string;
}

export interface MessageLogListResponse {
  total: number;
  items: MessageLogSummary[];
}
