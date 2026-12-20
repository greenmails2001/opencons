import { apiGet, apiPost } from '@/shared/lib/api';
import type { EvmMethod, PercentCompleteType } from './api';

export const EVM_METHODS = ['linear', 'milestone', 'zero_hundred'] as const;
export type EvmSource = 'override' | 'wbs' | 'project';

export interface EvmActivityConfig {
  id: string;
  name: string;
  wbs_code: string;
  activity_type: string;
  activity_code: string | null;
  parent_id: string | null;
  method: EvmMethod;
  source: EvmSource;
  wbs_method: EvmMethod | null;
  percent_complete_type: PercentCompleteType;
}

export interface EvmTemplateStep {
  name: string;
  weight: string | number;
  offset_days: number;
}

export interface EvmConfiguration {
  project_method: EvmMethod;
  activities: EvmActivityConfig[];
  templates: { id: string; name: string; steps: EvmTemplateStep[] }[];
  history: {
    id: string;
    created_at: string;
    effective_on?: string;
    kind: EvmActionKind | 'outline';
    changed_count: number;
    undone: boolean;
    can_undo?: boolean;
    action?: EvmConfigAction | { kind: 'outline' } | null;
  }[];
  code_values: { id: string; label: string; dictionary_id: string; dictionary_name: string }[];
}

export type EvmActionKind = 'bulk' | 'project' | 'wbs' | 'rule' | 'template_save' | 'template_apply' | 'undo';

export interface EvmConfigAction {
  kind: EvmActionKind;
  method?: EvmMethod | null;
  activity_ids?: string[];
  wbs_id?: string;
  activity_code?: string;
  activity_type?: string;
  code_value_id?: string;
  work_package_value_id?: string;
  template_id?: string;
  template_name?: string;
  steps?: EvmTemplateStep[];
  change_id?: string;
}

export interface EvmPreviewMetrics {
  planned_value: string | number;
  earned_value: string | number;
  actual_cost: string | number;
  spi: string | number | null;
  cpi: string | number | null;
}

export interface EvmConfigPreview {
  preview_token: string;
  changed_count: number;
  matched_count: number;
  rows: { id: string; name: string; before: EvmMethod; after: EvmMethod }[];
  before: EvmPreviewMetrics;
  after: EvmPreviewMetrics;
  warnings: string[];
  applied: boolean;
}

export const evmConfigKey = (scheduleId: string) => ['schedule', scheduleId, 'evm-config'] as const;
const configPath = (scheduleId: string) => `/v1/schedule/schedules/${scheduleId}/evm-config`;

export const evmConfigApi = {
  get: (scheduleId: string) => apiGet<EvmConfiguration>(configPath(scheduleId)),
  change: (scheduleId: string, body: { action: EvmConfigAction; as_of_date: string; preview_token?: string }) =>
    apiPost<EvmConfigPreview>(configPath(scheduleId), body),
};
