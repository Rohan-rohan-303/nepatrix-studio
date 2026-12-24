export type StoryStatus =
  | 'IDEA'
  | 'SHORTLISTED'
  | 'RESEARCHING'
  | 'SCRIPTING'
  | 'RECORDING'
  | 'ASSEMBLY'
  | 'EDITING'
  | 'READY'
  | 'PUBLISHED'
  | 'ARCHIVED'
  | 'KILLED';

export interface Story {
  slug: string;
  title: string;
  series: string;
  status: StoryStatus;
  priority: number;
  platforms: string[];
  owner: string;
  gates: Record<string, boolean>;
  confidential?: boolean;
  killed_reason?: string | null;
  created_at: string;
  updated_at: string;
}

export interface StoryCreateInput {
  slug: string;
  title: string;
  series?: string;
  status?: StoryStatus;
  priority?: number;
  platforms?: string[];
  owner?: string;
  gates?: Record<string, boolean>;
  confidential?: boolean;
}

export type StoryPatch = Partial<
  Pick<
    Story,
    'title' | 'series' | 'priority' | 'platforms' | 'owner' | 'gates' | 'confidential'
  >
>;

export interface ScriptBeat {
  name: string;
  text: string;
}

export interface Script {
  platform: string;
  language: string;
  hook: string;
  beats: ScriptBeat[];
  text: string;
  word_count: number;
  est_duration: number;
  based_on: string | null;
}

export interface ScriptVersion {
  version: string;
  script: Script;
}

export interface ScriptCreateInput {
  platform: string;
  language?: string;
  hook?: string;
  beats?: ScriptBeat[];
  text: string;
  based_on?: string | null;
  word_count?: number;
  est_duration?: number;
}

export type DiffKind = 'add' | 'remove' | 'equal' | 'meta';

export interface DiffLine {
  kind: DiffKind;
  text: string;
}

export interface ScriptDiff {
  a: string;
  b: string;
  unified: string;
  lines: DiffLine[];
}

export type SourceType = 'primary' | 'secondary' | 'discovery';

export interface Source {
  url: string;
  publisher: string;
  published_at: string | null;
  type: SourceType;
  verified: boolean;
  notes: string | null;
}

export interface SourcesPayload {
  sources: Source[];
  facts: string;
}

export type AssetState = 'local' | 'warm' | 'cold' | 'missing' | 'corrupt' | string;

export interface StorageEntry {
  sha256: string;
  path: string;
  state: AssetState;
  size: number;
  local_exists: boolean;
  local_hash_matches: boolean | null;
  changed: boolean;
  missing_local: boolean;
  pinned: boolean;
  locked_by: string | null;
}

export interface StorageSummary {
  entries: number;
  local_only: number;
  warm: number;
  cold: number;
  missing: number;
  corrupt: number;
  changed: number;
  missing_local: number;
  disk_usage_bytes: number;
  cache_usage_bytes: number;
  unpushed_commits: number;
  dirty_files: number;
}

export interface StorageStatus {
  entries: StorageEntry[];
  summary: StorageSummary;
}

export type StorageAction = 'push' | 'pull' | 'offload' | 'pin' | 'unpin' | 'lock' | 'unlock';
